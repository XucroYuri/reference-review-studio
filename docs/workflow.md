# From reference photos to dataset feedback

The pipeline can use local software or a remote ComfyUI host. Keep all media, model weights, and prompt/score logs in your local project directory. Use source assets you can process and track the source and usage terms of pose guides and other external assets.

1. **Inventory the source gallery.** Traverse the original albums. Record paths, sizes, checksum or near-duplicate groups, face clarity, pose and occlusions. Use a face embedding backend to propose identity groups for human confirmation. For a long-running gallery, test alternate same-role eras using image similarity as the primary signal and album dates as secondary evidence.
2. **Select candidate originals and identity anchors.** Balance close, medium and wider views, poses, scenes and wardrobes. Keep the full head visible and prefer clear near/mid-distance identity shots. Prepare both fuller and head-focused crops with original-coordinate provenance. Use a frontal view plus a matched view as a starting point for each new camera angle. Hold out separate source photos, ideally from different albums, for verification.
3. **Generate with isolated reference roles.** In an installed reference-edit workflow such as Qwen-Image 2.1, provide one or two identity photos and a separate guide for pose or expression as needed. A pose node can supply a selected view, or you can use a neutral skeleton exported by an OpenPose editor. Specify actual framing boundaries, screen-left/right orientation, observable brow/eye/mouth action and the new clothing. Use one output per shot and persist the graph, seed, reference identities and filenames. For adult realistic-character baselines, choose clean head and neck references, with ordinary clothing and no accessories unless part of the character definition.
4. **Audit generation.** Run small same-seed controls for reference choice, crop size and prompt change. Pose guidance may improve limb placement while leaving identity or framing weak. Gallery-scale widening tends to make the face smaller. Record exact coverage and review the visual axes individually. For illustrated characters, validate design cues separately from visual style.
5. **Open in Review Studio.** Import generated assets and only the reference images used for each shot, plus clearly labeled evaluation and body reference images where appropriate. Add target/alternative prompts for specific verifiable requirements. Run EmbeddingGemma 2 locally, import independent face evidence if available, and review each dimension. Use the human decision and its rationale to plan any re-run.
6. **Iterate and select.** Use repeated low scores to identify the failing variable. Vary one control at a time, retain failed or ambiguous comparisons as evidence, and choose a diverse crop set after visual review. Compare resulting LoRAs under matched training and validation. High consistency scores alone do not demonstrate training generalization.

## Compile a generation batch

The included Qwen-Image 2.1 API template uses compatible local ComfyUI loaders, `TextEncodeQwenImage21` and `QwenImage21Cache`. Set `models` in the shot config to the exact names registered on your server. Copy reference images to ComfyUI's `input` or upload them there, and use their input-relative paths. This example produces same-seed branches with two identity references and an optional third pose guide.

```sh
python tools/compile_qwen.py --spec examples/qwen_shots.json --out .local/workflow_api.json
```

Send the generated graph in the `prompt` field to your ComfyUI `/prompt` API. Alternatively, configure the integrated CFX PoseWear node as the third reference using `posewear` on a shot. An independent COCO-18 OpenPose JSON can be rendered with `python tools/openpose_reference.py --pose pose.json --out stride.png`. Check model and node availability before batch submission.

Keep generated images and real training sources distinguishable. The project uses data and model paths supplied by operators. Image generation, pose extraction, embedding execution and model training are separate stages, with the review UI on loopback. The synthetic demo exercises the review experience without a GPU or a private gallery.
