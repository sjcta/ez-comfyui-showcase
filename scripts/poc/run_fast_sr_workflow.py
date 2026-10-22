#!/usr/bin/env python3
"""Execute an unregistered Fast SR workflow against an existing H3 output.

NVIDIA is unavailable on this audited host. Auto never silently uses CPU resize.
SeedVR2 currently requires a file bridge; only the Real-ESRGAN tensor core is reusable.
"""
import argparse
import json
from pathlib import Path
import subprocess
import time


def main():
    p=argparse.ArgumentParser()
    p.add_argument('workflow')
    p.add_argument('--input')
    p.add_argument('--output')
    p.add_argument('--backend',choices=['auto','nvidia_vsr','realesrgan','seedvr2'])
    p.add_argument('--quality',choices=['fast','balanced','quality'])
    args=p.parse_args()
    w=json.loads(Path(args.workflow).read_text())
    a=w['interface'].copy()
    for key in ('input','backend','quality'):
        if getattr(args,key) is not None:a[key]=getattr(args,key)
    output=Path(args.output or w['output'])
    if output.exists():p.error('output already exists')
    if a['artifact_reduction']!=0:p.error('artifact_reduction != 0 is not validated; refusing ineffective control')
    if a['quality'] not in ('fast','balanced','quality'):p.error('invalid quality')
    if min(a['target_width'],a['target_height'])<=0 or a['target_width']%2 or a['target_height']%2:p.error('dimensions must be positive and even')
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height,nb_frames,r_frame_rate','-of','json',a['input']]))['streams'][0]
    if a.get('scale') and (abs(probe['width']*a['scale']-a['target_width'])>2 or abs(probe['height']*a['scale']-a['target_height'])>2):p.error('scale disagrees with target dimensions')
    backend=a['backend']
    if backend=='auto':backend='seedvr2' if a['quality']=='quality' else 'realesrgan'
    if backend=='nvidia_vsr':p.error('UNSUPPORTED: audited nvidia-vfx wheel has no Linux ARM64 binary')
    if backend not in ('seedvr2','realesrgan'):p.error('invalid backend')
    output.parent.mkdir(parents=True,exist_ok=True)
    start=time.perf_counter()
    commands=[]
    runtime=w['runtime']
    encoder=runtime.get('encoder','h264_nvenc')
    if encoder not in ('h264_nvenc','hevc_nvenc'):p.error('invalid encoder')
    if backend=='realesrgan':
        model=runtime['realesrgan_fast_model'] if a['quality']=='fast' else runtime['realesrgan_balanced_model']
        cmd=[runtime['python'],str(Path(__file__).with_name('fast_sr.py')),'--input',a['input'],'--output',str(output),
            '--backend','realesrgan','--quality',a['quality'],'--target_width',str(a['target_width']),
            '--target_height',str(a['target_height']),'--model',model,'--encoder',encoder]
        commands.append(cmd)
        subprocess.run(cmd,check=True)
    else:
        intermediate=output.with_suffix('.seedvr2-intermediate.mp4')
        if intermediate.exists():p.error('intermediate already exists')
        cmd=[runtime['python'],runtime['seedvr2_cli'],a['input'],'--output',str(intermediate),
            '--model_dir',runtime['seedvr2_model_dir'],'--dit_model','seedvr2_ema_3b_fp16.safetensors',
            '--resolution',str(min(a['target_width'],a['target_height'])),'--max_resolution',str(max(a['target_width'],a['target_height'])),
            '--batch_size','5','--uniform_batch_size','--temporal_overlap','1','--attention_mode','sdpa',
            '--color_correction','lab','--video_backend','ffmpeg','--dit_offload_device',runtime.get('seedvr2_offload','cpu'),
            '--vae_offload_device',runtime.get('seedvr2_offload','cpu'),'--seed','42']
        if runtime.get('seedvr2_chunk_size'):
            cmd+=['--chunk_size',str(runtime['seedvr2_chunk_size'])]
        if runtime.get('seedvr2_vae_tiled'):
            cmd+=['--vae_encode_tiled','--vae_decode_tiled','--vae_encode_tile_size','768',
                  '--vae_decode_tile_size','768','--vae_encode_tile_overlap','128','--vae_decode_tile_overlap','128']
        if runtime.get('seedvr2_cache'):
            cmd+=['--cache_dit','--cache_vae']
        commands.append(cmd)
        subprocess.run(cmd,check=True)
        cmd=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-i',str(intermediate),'-i',a['input'],
            '-map','0:v:0','-map','1:a?','-vf',f"scale={a['target_width']}:{a['target_height']}:flags=lanczos,setsar=1",
            '-c:v',encoder,'-preset','p4','-rc','constqp','-qp','18','-pix_fmt','yuv420p','-c:a','copy','-movflags','+faststart',str(output)]
        if encoder=='hevc_nvenc':cmd[-1:-1]=['-tag:v','hvc1']
        commands.append(cmd)
        subprocess.run(cmd,check=True)
    final=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height,nb_frames,r_frame_rate','-of','json',str(output)]))['streams'][0]
    if final['width']!=a['target_width'] or final['height']!=a['target_height'] or final['nb_frames']!=probe['nb_frames'] or final['r_frame_rate']!=probe['r_frame_rate']:
        raise RuntimeError('output geometry/frame count/rate validation failed')
    result={'status':'PASS','selected_backend':backend,'interface':a,'output':str(output),'probe':final,
        'wall_seconds':time.perf_counter()-start,'commands':commands,'fresh_h3_generation':False,
        'copy_path':'CPU decode -> CUDA SR -> CPU RGB pipe -> NVENC' if backend=='realesrgan' else 'upstream CLI file bridge -> NVENC remux/transcode'}
    Path(str(output)+'.workflow.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)


if __name__=='__main__':main()
