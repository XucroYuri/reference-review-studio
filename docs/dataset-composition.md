# Composition rules for reference-guided datasets

A reference-edit model reproduces a face well but has its own full-body proportions. Measured on one model, generated full-body images stayed at roughly 5.1-5.6 estimated heads of body while the source characters spanned 4.0-4.6, and neither reference images, body text, a skeleton guide, nor a rescaled skeleton moved that band. Treat body identity as a property of source photographs, not of edits.

## Assign each axis to the source that can support it

| Training axis | Reliable source | Notes |
|---|---|---|
| Face identity across age, makeup, retouching | real photos, plus generated angles reviewed per item | hold out whole albums; keep a face score and a human like/dislike decision |
| Body proportions, silhouette | real full-body and half-body photos | select them in the album desk and export originals or square crops |
| Pose and gestures | real photos and pose-guided generation | verify limbs and support points per image |
| Expression and gaze | generation with explicit scene and expression text | cheap to vary, strong results |
| Wardrobe and styling | generation with a curated wardrobe catalog | keep one neutral control arm |
| Scene and lighting | generation | keep scene clues short and visible |

For a face LoRA, generated crops are useful; for a body or full-look LoRA, train on the real full-body subset instead. Do not label a generated full-body image as body-accurate just because its face matched.

## Review gates before an image enters training

1. Identity: single face, comparable angle, face score above your calibrated line, and a human `like` decision.
2. Framing: crop contains the whole head and does not cut the shoulders at an angle that changes apparent width.
3. Prompt match: pose, expression, wardrobe and scene judged on their own star dimensions.
4. Body: only from real photos, or accept the model prior explicitly; mark generated body views as body-unverified.
5. Source hygiene: no duplicate or near-duplicate frames between train and validation, and original coordinate provenance for every crop.

## Practical pipeline

1. Prepare identity anchors and a body reference set from the real gallery (album desk).
2. Generate upper-body and medium framings for face, expression, wardrobe and scene variety.
3. Keep real full-body photos for body and silhouette coverage.
4. Review both pools in the review desk, record 0-5 stars and the like/dislike decision, and export feedback.
5. Fit the preference direction from feedback, then adjust reference selection and prompt variables one at a time. Retrain only after the reviewed pool changes.
