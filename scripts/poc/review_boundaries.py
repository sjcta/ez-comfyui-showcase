#!/usr/bin/env python3
"""Compare source and SR around two SeedVR2 chunk boundaries."""
import argparse
from pathlib import Path
import cv2
import numpy as np

p = argparse.ArgumentParser()
p.add_argument('directory')
a = p.parse_args()
root = Path(a.directory)
rows = []
for idx in [50, 51, 52, 84, 85, 86]:
    panels = []
    for name in ['input.mp4', 'router_2k.mp4', 'seedvr2_resident_2k.mp4']:
        cap = cv2.VideoCapture(str(root / name))
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        cap.release()
        if not ok:
            raise ValueError(f'Missing frame {idx}: {name}')
        frame = cv2.resize(frame, (192, 344))
        cv2.putText(frame, f'{name[:8]} f{idx}', (5, 17), cv2.FONT_HERSHEY_SIMPLEX, .38, (0, 255, 255), 1)
        panels.append(frame)
    rows.append(np.hstack(panels))
cv2.imwrite(str(root / 'analysis/chunk-boundary-review.jpg'), np.vstack(rows))
