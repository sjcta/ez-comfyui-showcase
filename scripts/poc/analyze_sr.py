#!/usr/bin/env python3
"""No-reference SR comparison. Temporal residuals are proxies, not MOS/VMAF."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def main():
    import cv2
    import numpy as np
    p=argparse.ArgumentParser()
    p.add_argument('--input',required=True)
    p.add_argument('--output-dir',required=True)
    p.add_argument('videos',nargs='+')
    a=p.parse_args()
    dest=Path(a.output_dir)
    dest.mkdir(parents=True,exist_ok=True)
    def read(path):
        cap=cv2.VideoCapture(path)
        frames=[]
        while True:
            ok,f=cap.read()
            if not ok:break
            frames.append(cv2.resize(f,(384,688),interpolation=cv2.INTER_AREA).astype(np.float32)/255)
        cap.release()
        return np.array(frames)
    ref=read(a.input)
    results=[]
    for path in [a.input]+a.videos:
        frames=read(path)
        if frames.shape!=ref.shape:
            raise ValueError(f'frame count mismatch: {path}: {frames.shape} != {ref.shape}')
        delta=np.mean(np.abs(np.diff(frames,axis=0)),axis=(1,2,3))
        residual=frames-ref
        # A change in source-relative residual can reveal introduced temporal changes,
        # but motion, sharper edges and denoising also affect it.
        temporal=np.mean(np.abs(np.diff(residual,axis=0)),axis=(1,2,3))
        probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',path]))
        pcm=subprocess.check_output(['ffmpeg','-v','error','-i',path,'-map','0:a:0','-f','s16le','-'])
        results.append({'file':path,'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),
            'probe':probe,'audio_pcm_sha256':hashlib.sha256(pcm).hexdigest(),
            'frame_delta_mean':float(delta.mean()),'frame_delta_p95':float(np.percentile(delta,95)),
            'source_residual_temporal_mean':float(temporal.mean()),
            'source_residual_temporal_p95':float(np.percentile(temporal,95)),
            'chunk17_boundary_residual_deltas':{str(i):float(temporal[i-1]) for i in range(17,len(frames),17)},
            'per_frame_delta':delta.tolist(),'per_frame_source_residual_temporal':temporal.tolist(),
            'VMAF':None,'LPIPS':None,'reference_metric_reason':'No aligned true HR reference; source is not HR ground truth',
            'subjective_quality':'contact sheets generated; sampled review in report; no human MOS; numeric proxies are not perceptual scores'})
        # Five chronological views and same-coordinate face/hand crops, not an AI edit.
        cap=cv2.VideoCapture(path)
        sheets=[]
        for idx in [0,26,53,80,106]:
            cap.set(cv2.CAP_PROP_POS_FRAMES,idx)
            ok,f=cap.read()
            if not ok:raise ValueError('missing review frame')
            h,w=f.shape[:2]
            portrait=cv2.resize(f,(256,459))
            face=f[int(h*.095):int(h*.285),int(w*.34):int(w*.65)]
            hands=f[int(h*.335):int(h*.46),int(w*.34):int(w*.66)]
            panel=np.vstack([portrait,cv2.resize(face,(256,240)),cv2.resize(hands,(256,160))])
            cv2.putText(panel,f'frame {idx}',(8,20),cv2.FONT_HERSHEY_SIMPLEX,.55,(0,255,255),1)
            sheets.append(panel)
        cap.release()
        cv2.imwrite(str(dest/(Path(path).stem+'-review.jpg')),np.hstack(sheets))
    (dest/'analysis.json').write_text(json.dumps(results,indent=2)+'\n')
    print(json.dumps([{k:v for k,v in r.items() if k not in ('probe','per_frame_delta','per_frame_source_residual_temporal')} for r in results],indent=2))


if __name__=='__main__':main()
