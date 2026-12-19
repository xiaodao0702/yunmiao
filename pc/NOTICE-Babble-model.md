# Babble face model notice

`model.onnx` is the Project Babble face-tracking model ("EFFB0E11BS128V7.5"),
from https://github.com/Project-Babble/ProjectBabble
(path `BabbleApp/Models/EFFB0E11BS128V7.5/onnx/model.onnx`), used unmodified.

- License: Babble Software Distribution License 1.0 — non-commercial, copyleft.
  See `LICENSE.babble.md` in this folder.
- Commercial use requires a separate license from Project Babble.
- Input: 224×224 grayscale (float32, value / 255), NCHW `[1,1,224,224]`.
- Output: 45 mouth/cheek/tongue blendshapes.

This app runs the model on-device (ONNX Runtime) and sends the results to VRChat
through OSC `/tracking/face/v1` (102-byte Unified Expressions blob).
