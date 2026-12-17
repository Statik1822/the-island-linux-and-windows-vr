"""Finds your webcams: takes one photo from each and saves it as camtest_<number>.jpg in the SpaceGame folder."""
import os
import cv2
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
found = []
for i in range(5):
    cap = cv2.VideoCapture(i, cv2.CAP_DSHOW)
    if not cap.isOpened():
        continue
    for _ in range(8):                 # let the camera settle its exposure
        ok, img = cap.read()
    cap.release()
    if ok and img is not None:
        path = os.path.join(root, f"camtest_{i}.jpg")
        cv2.imwrite(path, img)
        found.append(i)
        print(f"  Camera {i}: {img.shape[1]}x{img.shape[0]} -> camtest_{i}.jpg")
print(f"\n  Found {len(found)} camera(s): {found}" if found else "\n  No cameras found.")
