#!/usr/bin/env python3
"""Standalone PoC: bounded frame SR, raw pipe to NVENC, original audio passthrough.

No ComfyUI registration. The tensor processing core uses NCHW RGB CUDA float [0,1].
"""
import argparse
import json
from pathlib import Path
import subprocess
import time


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--input', required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--target_width', type=int, required=True)
    p.add_argument('--target_height', type=int, required=True)
    p.add_argument('--scale', type=float)
    p.add_argument('--quality', choices=['fast', 'balanced', 'quality'], default='balanced')
    p.add_argument('--backend', choices=['auto', 'nvidia_vsr', 'realesrgan', 'seedvr2', 'lanczos'], default='auto')
    p.add_argument('--artifact_reduction', type=float, default=0)
    p.add_argument('--model')
    p.add_argument('--tile', type=int, default=256)
    p.add_argument('--encoder', choices=['h264_nvenc', 'hevc_nvenc'], default='h264_nvenc')
    args = p.parse_args()
    if min(args.target_width, args.target_height) <= 0 or args.target_width % 2 or args.target_height % 2:
        p.error('target dimensions must be positive and even')
    if args.artifact_reduction != 0:
        p.error('artifact_reduction is not implemented for validated PoC backends; use 0')
    backend = 'realesrgan' if args.backend == 'auto' else args.backend
    if backend not in ('realesrgan', 'lanczos'):
        p.error(f'{backend} requires its separate upstream sample/CLI; no silent fallback')
    if backend == 'realesrgan' and (not args.model or not Path(args.model).is_file()):
        p.error('--model must point to an existing Real-ESRGAN checkpoint')
    if args.tile < 32:
        p.error('--tile must be at least 32')
    if Path(args.output).exists():
        p.error('output exists; choose a new path')
    info = json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
        '-show_entries','stream=width,height,r_frame_rate,nb_frames','-of','json',args.input]))['streams'][0]
    iw, ih = info['width'], info['height']
    if args.scale and (abs(iw * args.scale - args.target_width) > 2 or abs(ih * args.scale - args.target_height) > 2):
        p.error('scale and target dimensions disagree by more than even-pixel rounding')
    start = time.perf_counter()
    base = ['ffmpeg','-hide_banner','-loglevel','error','-nostdin']
    enc = ['-c:v',args.encoder,'-preset','p4','-rc','constqp','-qp','18','-pix_fmt','yuv420p',
           '-c:a','copy','-movflags','+faststart',args.output]
    if args.encoder == 'hevc_nvenc':
        enc[-1:-1] = ['-tag:v','hvc1']
    if backend == 'lanczos':
        subprocess.run(base + ['-i',args.input,'-map','0:v:0','-map','0:a?', '-vf',
            f'scale={args.target_width}:{args.target_height}:flags=lanczos,setsar=1'] + enc,check=True)
        frames = int(info['nb_frames'])
        gpu = None
    else:
        import cv2
        import numpy as np
        import torch
        from spandrel import ModelLoader
        torch.set_num_threads(4)
        model = ModelLoader().load_from_file(args.model).eval().cuda().half()
        torch.cuda.reset_peak_memory_stats()
        load_seconds = time.perf_counter() - start
        model_scale = model.scale
        cap = cv2.VideoCapture(args.input)
        proc = subprocess.Popen(base + ['-f','rawvideo','-pix_fmt','rgb24','-s',
            f'{args.target_width}x{args.target_height}','-r',info['r_frame_rate'],'-i','pipe:0',
            '-i',args.input,'-map','0:v:0','-map','1:a?'] + enc,stdin=subprocess.PIPE)
        frames = 0
        try:
            with torch.inference_mode():
                while True:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    x = torch.from_numpy(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)).permute(2,0,1).unsqueeze(0).cuda().half()/255
                    y = torch.empty((1,3,ih*model_scale,iw*model_scale),device='cuda',dtype=torch.float16)
                    # Halo cropping avoids independent hard tile edges. No model mutation.
                    for top in range(0,ih,args.tile):
                        for left in range(0,iw,args.tile):
                            bottom,right=min(top+args.tile,ih),min(left+args.tile,iw)
                            t,l=max(0,top-32),max(0,left-32)
                            b,r=min(ih,bottom+32),min(iw,right+32)
                            tile=model(x[:,:,t:b,l:r])
                            y[:,:,top*model_scale:bottom*model_scale,left*model_scale:right*model_scale] = tile[:,:,
                                (top-t)*model_scale:(bottom-t)*model_scale,(left-l)*model_scale:(right-l)*model_scale]
                    y = torch.nn.functional.interpolate(y.float(),size=(args.target_height,args.target_width),mode='bicubic',align_corners=False,antialias=True)
                    out = (y.clamp(0,1)*255).round().byte().squeeze(0).permute(1,2,0).contiguous().cpu().numpy()
                    proc.stdin.write(out.tobytes())
                    frames += 1
                    if frames % 12 == 0:
                        print(json.dumps({'frames':frames,'elapsed':time.perf_counter()-start}),flush=True)
            proc.stdin.close()
            if proc.wait() != 0:
                raise RuntimeError('NVENC failed')
        finally:
            cap.release()
            if proc.poll() is None:
                proc.terminate()
                proc.wait()
        if frames != int(info['nb_frames']):
            raise RuntimeError('decoded frame count differs from input')
        gpu={'allocated_bytes':torch.cuda.max_memory_allocated(),'reserved_bytes':torch.cuda.max_memory_reserved(),
             'load_seconds':load_seconds,'model_scale':model_scale}
    elapsed=time.perf_counter()-start
    result={'status':'PASS','backend':backend,'quality':args.quality,'quality_note':'label only; fixed benchmark preset',
        'frames':frames,'total_seconds':elapsed,'fps':frames/elapsed,'torch_peak':gpu,'parameters':vars(args)}
    Path(args.output+'.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)


if __name__ == '__main__':
    main()
