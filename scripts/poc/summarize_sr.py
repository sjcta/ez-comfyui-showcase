#!/usr/bin/env python3
"""Summarize raw measurements; missing/failed backends never receive invented scores."""
import argparse
import csv
import json
from pathlib import Path


def main():
    p=argparse.ArgumentParser()
    p.add_argument('directory')
    a=p.parse_args()
    root=Path(a.directory)
    analysis={Path(r['file']).name:r for r in json.loads((root/'analysis/analysis.json').read_text())}
    specs=[('A','original',None,'input.mp4'),('B','lanczos','lanczos','lanczos_2k.mp4'),
        ('C','nvidia_vsr',None,None),('D','realesrgan_x2plus','realesrgan','realesrgan_2k.mp4'),
        ('D-fast','realesr_general_x4v3','fast_router','router_2k.mp4'),
        ('E-failed','seedvr2_untiled','seedvr2',None),
        ('E','seedvr2_cpu_cached_stream_tiled','seedvr2_resident','seedvr2_resident_2k.mp4'),
        ('F','h3_regenerate_2k',None,None),
        ('4K-failed','realesr_general_x4v3_h264','fast_router_4k',None),
        ('4K','realesr_general_x4v3_hevc','fast_router_4k_hevc','router_4k_hevc.mp4')]
    rows=[]
    for ident,backend,prefix,file in specs:
        r={'id':ident,'backend':backend,'status':{'A':'BASELINE','C':'UNSUPPORTED_ARM64_WHEEL','F':'BLOCKED_INPUT_SPEC'}.get(ident,'PENDING'),
            'total_seconds':None,'fps':None,'frames':None,'width':None,'height':None,
            'peak_gpu_process_mib':None,'peak_torch_allocated_mib':None,'peak_system_used_gib':None,
            'minimum_mem_available_gib':None,'VMAF':None,'LPIPS':None,
            'full_reference_metric_reason':'No aligned real HR ground truth',
            'temporal_stability':'proxy only; complete playback review pending',
            'face_hands_texture':'sampled visual review in report; gloves limit finger assessment',
            'hallucination':'not measurable against unknown HR truth',
            'flicker':'proxy only; not optical-flow compensated',
            'subjective_quality':'no human MOS available','relative_monetary_cost':None,
            'cost_note':'local processing wall time only; no power/billing measurement'}
        if prefix and (root/(prefix+'.measure.json')).exists():
            m=json.loads((root/(prefix+'.measure.json')).read_text())
            r.update(status=m['status'],total_seconds=m['wall_seconds'],
                peak_system_used_gib=m['sampled_peak_system_used_bytes']/1024**3,
                minimum_mem_available_gib=m['minimum_available_bytes']/1024**3)
            group=[s['poc_group_gpu_mib'] for s in m['samples'] if s.get('poc_group_gpu_mib') is not None]
            if group:r['peak_gpu_process_mib']=max(group)
            elif ident in ('D','E-failed'):
                pid=m['pid']
                if ident=='E-failed':
                    records=json.loads((root/'seedvr2-process-provenance.json').read_text())
                    pid=next(x['pid'] for x in records if x['role']=='seedvr2')
                values=[]
                for s in m['samples']:
                    for line in s['gpu_processes'].splitlines():
                        fields=line.split(',')
                        if len(fields)==2 and fields[0].strip()==str(pid):
                            try:values.append(float(fields[1]))
                            except ValueError:pass
                if values:r['peak_gpu_process_mib']=max(values)
        if file and file in analysis:
            v=analysis[file]
            probe=next(s for s in v['probe']['streams'] if s['codec_type']=='video')
            r.update(frames=int(probe['nb_frames']),width=probe['width'],height=probe['height'],
                frame_delta_mean=v['frame_delta_mean'],source_residual_temporal_mean=v['source_residual_temporal_mean'],
                audio_pcm_sha256=v['audio_pcm_sha256'],file_bytes=(root/file).stat().st_size)
            if r['status']=='PASS':r['fps']=r['frames']/r['total_seconds']
        else:r.update(frame_delta_mean=None,source_residual_temporal_mean=None,audio_pcm_sha256=None,file_bytes=None)
        if file and (root/(file+'.json')).exists():
            sr=json.loads((root/(file+'.json')).read_text())
            if sr.get('torch_peak'):r['peak_torch_allocated_mib']=sr['torch_peak']['allocated_bytes']/1024**2
        rows.append(r)
    (root/'benchmark.json').write_text(json.dumps(rows,indent=2)+'\n')
    with (root/'benchmark.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    print(json.dumps(rows,indent=2))


if __name__=='__main__':main()
