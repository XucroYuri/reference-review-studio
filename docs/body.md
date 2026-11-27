# Body and proportion fidelity

Reference-guided editing preserves the visible face but often loses the subject's body. When a workflow only supplies face references, the generated body can converge toward a generic average: same head-to-body ratio, shoulder width and hip silhouette across different characters. This page describes a cheap way to describe, inject and audit body traits without a second detector model.

## 1. Fuzzy body profile with an embedding model

`tools/body_profile.py` uses a local multimodal embedding model (for example **EmbeddingGemma 2**) to rank photos against descriptive archetypes instead of regressing exact measurements. It covers five dimensions:

| Key | Archetypes |
|---|---|
| `head_body` | about 5.5–6, 6.5, 7, 7.5, 8+ heads tall |
| `silhouette` | inverted triangle, H-line, pear, hourglass |
| `curvature` | full curves, natural medium, slender, athletic |
| `leg_torso` | long legs with high waist, balanced, shorter legs |
| `frame` | narrow, medium, broad frame |

Each image gets a probability distribution per dimension. A role profile aggregates the distributions over photos that score highest for full-body framing. The result is intentionally directional, not anthropometric: treat it as a vocabulary for prompts and a coarse audit signal, and verify with human review.

```sh
python tools/body_profile.py \
  --roots roles.json --generated generated.json --pose-refs pose_dir \
  --model /path/to/embeddinggemma-2 --out body_profiles.json
```

`roles.json` maps a role name to a gallery root, `generated.json` maps a role name to generated image paths. Keep sampling bounded (`--sample`) so a large gallery costs minutes, not hours.

## 2. Framing-aware prompt injection

`tools/body_prompt.py` maps what is actually visible at each framing to the attributes that may be described:

| Framing | Injected attributes |
|---|---|
| close | none — face and neck only |
| upper | frame |
| medium | frame, silhouette, curvature |
| full | head-body, frame, silhouette, curvature, leg-torso |

A close-up must never claim leg length or hip width that cannot appear. Use `fragment()` for a standalone clause, or `inject()` to place it before the closing quality clause while replacing any previous body clause:

```sh
python tools/body_prompt.py --profiles body_profiles.json --role "role_a" --framing full
```

## 3. Body references as an extra image slot

Select full-body originals in the album desk and pass one as a third reference image. In the included Qwen compiler a PoseWear shot may now use two identity references plus one body reference; the prompt should state that the third image defines body proportions only, while the pose guide defines limb placement. Validate this arm against the same seed without a body reference. A reference can help, change nothing, or leak wardrobe and scene; compare before adopting it.

## 4. Pose references can carry the wrong body

A pose reference may be a photograph or a stylized 3D mannequin with fashion proportions (small head, long legs). Passing it as an editing reference can transfer those proportions. Two cheap checks with the profiles above:

- **Within-role vs within-pose similarity.** If generated bodies are more similar across roles sharing one pose than across poses within one role, the pose guide is dominating the body.
- **Pose-reference similarity.** Compare each generated image's body vector with its pose guide's profile and with the role profile. Consistently higher similarity to the guide is evidence of leakage.

Mitigations, roughly in order of preference:

1. Use a skeleton or line-art pose guide (for example DWPose/OpenPose output) instead of the original photo, so no body appearance can transfer; feed the character's own body reference separately.
2. Keep the photo guide but pair it with a body reference and an explicit body clause, then verify with the checks above.
3. Crop or mask the guide to the limb arrangement, removing face and torso shading.
4. Separate pose and appearance into different controls when the workflow supports it.

Validation caveat: on one reference-edit model at matched seed, a real full-body reference, directional body text, a mannequin-to-skeleton guide swap, and a vertically rescaled skeleton guide were each tested. None moved measured whole-body proportions toward the source characters; outputs stayed inside a narrow prior (about 5.1-5.6 times the estimated head height) while the real photos spanned a wider range (about 4.0-4.6). A skeleton guide alone also weakened pose adherence, and a 10% skeleton rescale changed nothing measurable. The pose guide is therefore a weak explanation: the dominant factor is the model's own full-body prior. Treat image- and text-level body conditioning as unproven until measured on your own model. When proportions matter, prefer training on real full-body photographs, a two-stage pipeline with an explicit body control stage, or restrict generated images to framings where body proportions are not the criterion; `tools/skeleton_rescale.py` can prepare a target-proportion guide for models that do follow it.

## Audit and next iteration

`tools/body_consistency.py` reports role-vs-generated and generated-vs-pose-guide similarity, plus pairwise separation between role centroids. Treat it as triage: confirm with visual review and the 0–5 star dimensions in the review desk (`upper_body`, `waist_hips`, `legs`). Then change one variable per run — body reference, prompt clause, or pose-guide type — and keep matched seeds.
