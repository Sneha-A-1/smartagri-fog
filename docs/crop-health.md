# Crop health (Phases 6b and 7f)

Crop health trains classifiers on your own labelled leaf photos and diagnoses new photos with the best one. Everything runs on the laptop's CPU: there is no GPU. The hand-crafted measurements need nothing to download; the optional deep models (Phase 7f, below) need PyTorch and download ImageNet weights once.

- **In the platform:** Agri-intelligence → **Crop health**. There are four tabs:
  - *Photo collections*: upload, browse, and write advice per class.
  - *Train and compare*: compare classifiers on a collection.
  - *Deep models*: compare a CNN, ResNet-18 and EfficientNet-B0 with the measurements (Phase 7f).
  - *Diagnose*: predict the class of new photos with a saved model version.
- **Command line:**
  ```powershell
  uv run smartagri plugins run analysis:crop_health --params docs\data\samples\crop-health-synthetic.json --out results\leaves
  ```
- **Report:** a finished training run exports to PDF, Excel and LaTeX from the Reports page or with `smartagri report`, like any job.

## Preparing photos

Upload **one ZIP file**, laid out in one of two ways.

1. **One folder per class.** For example `healthy/…jpg`, `early_blight/…jpg`, `leaf_spot/…png`. A single top folder (the usual result of zipping a folder) is ignored.
2. **A `labels.csv` at the top** with the columns `file,label` and, optionally, `group`.
   - A *group* is a set of photos that must never be split between training and testing, for example several photos of the same leaf or plant.
   - Without groups, two photos of one leaf can land on both sides of a split. The test then partly measures recognising that leaf again, and the scores look better than they are.

**What is accepted**

- JPEG, PNG, BMP, TIFF and WebP photos.
- Up to 1 GB, 20,000 photos and 60 classes.
- At least two classes. Classes with fewer photos (or groups) than folds are left out of training, with a note.

**How the archive is handled**

- Photos are read straight from the ZIP and never unpacked, so names inside the archive cannot write files anywhere.
- Unreadable photos and other files are skipped and counted.

**Best results:** one leaf, filling most of the photo, on a plain background (paper, cloth, a table), in daylight without strong shadows.

### Try it with the synthetic sample

`docs/data/samples/synthetic-leaves.zip` holds 240 **drawn** leaves in five "classes":

- healthy;
- leaf_spot (small dark spots with yellow halos);
- blight (large brown patches);
- powdery_mildew (white blobs);
- chlorosis (yellowing).

Each drawn leaf is "photographed" twice, and `labels.csv` groups the two photos.

These are not real disease images. Upload them with origin **synthetic**. Every result built on them is then marked as synthetic.

Regenerate the file with:

```powershell
uv run python -m smartagri_core.vision.samples docs\data\samples\synthetic-leaves.zip
```

### Real photos: PlantVillage

PlantVillage (Hughes & Salathé 2015; Mohanty, Hughes & Salathé 2016) has 54,306 photos of healthy and diseased leaves of 14 crops (38 classes), taken in a lab on plain backgrounds. Meta-Album lists the original release as CC0 1.0 (public domain); cite the papers anyway.

The platform can turn a local copy into an upload-ready ZIP. The leaf numbers from the dataset's `leaf-map.json` go into the group column, so photos of the same leaf stay together.

1. Download only the tomato photos and the leaf map (about 18,000 photos). This needs Git, which you already have.
   ```powershell
   cd D:\
   mkdir data -Force; cd data
   git clone --filter=blob:none --no-checkout --depth 1 https://github.com/spMohanty/PlantVillage-Dataset.git
   cd PlantVillage-Dataset
   git sparse-checkout set --no-cone "/raw/color/Tomato___*" "/leaf-map.json"
   git checkout
   ```
2. Build a ZIP with 300 seeded photos per class. Use `--per-class 0` for all of them.
   ```powershell
   cd D:\dev\smartagri-fog
   uv run python -m smartagri_core.vision.plantvillage D:\data\PlantVillage-Dataset --crop Tomato --per-class 300 --out D:\data\plantvillage-tomato-300.zip
   ```
3. Upload `D:\data\plantvillage-tomato-300.zip` on the *Photo collections* tab with origin **real**. For the source, write "PlantVillage, tomato classes, CC0".

Only about three-quarters of the photo names match the leaf map. The others become their own group, so a few near-duplicates may remain.

## What is measured

Each photo is resized to 128 × 128 pixels (adjustable from 64 to 256).

The leaf is then separated from the background: the background colour is estimated from the image border, and pixels whose colour is far from it count as leaf. Lightness counts less than colour, so shadows mostly stay background. The threshold is chosen automatically (Otsu's method), then holes are filled and the largest region is kept.

From the leaf pixels, 58 measurements are taken in four families:

| Family | Measurements |
| --- | --- |
| Colour (31) | Hue (circular mean and concentration), saturation, brightness, CIELAB a* and b* statistics; hue, saturation and brightness histograms |
| Lesions and spots (8) | Shares of the leaf that are green, yellow, brown, dark or pale; spots per 1000 leaf pixels, mean spot size, largest spot |
| Texture (16) | Uniform local binary patterns (8 neighbours, radius 1), grey-level co-occurrence contrast, homogeneity, energy and correlation, gradient strength |
| Leaf shape and size (3) | Leaf share of the photo, bounding-box aspect ratio, compactness |

- **Caching.** The measurements are stored next to the archive, keyed by its SHA-256. Later runs and re-training skip this step.
- **Speed.** On the development machine, measuring 685 PlantVillage photos took about 9 seconds.
- **What about deep networks?** They are on the **Deep models** tab: a small CNN, and ImageNet ResNet-18 and EfficientNet-B0 (frozen or fine-tuned), compared with these measurements on the same leaf-grouped folds. They need PyTorch (`uv sync --group deep`) and more time and memory. On the PlantVillage tomato sample, fine-tuned ResNet-18 reached a macro F1 of 0.934 against 0.822 for the measurements (see [Deep models](#deep-models-phase-7f) below and `docs/data/leaf-deep-plantvillage-tomato.json`).

## How the models are compared

Training uses exactly the [ML lab](ml-lab.md) protocol and the same classifiers:

- the same seeded folds for every model;
- scaling fitted inside each training fold;
- mean ± *corrected* 95% CI;
- corrected resampled t-tests against the best model (Holm-corrected);
- a majority-class baseline.

On top of that:

- **Groups.** With groups, each repetition is a shuffled, stratified *group* k-fold. A test checks that no group is ever on both sides.
- **Which measurements matter.** Permutation importance is computed per family: all the colour measurements are shuffled together, and so on.
- **Mistakes.** Misclassified photos are shown with their true and predicted class. They come from the first repetition, so each photo was predicted by a model that had not seen it. Look for patterns: lighting, background, early symptoms, or wrong labels.
- **Cost.** Training time per fold, prediction time and model size, as in the ML lab. Prediction time excludes measuring the photo.

## Diagnosis

Save a model from the leaderboard (*Save version*), then use the *Diagnose* tab. You can upload up to 20 photos at once.

- **How a version works.** As in the ML lab, a version is re-trained on demand from the same archive (checked by SHA-256), settings and seed. No model file is stored or loaded.
- **What each photo gets:**
  - the predicted class and the model's probabilities for the top three classes;
  - **cautions**, when any apply:
    - *No leaf found*: the photo could not be separated into leaf and background.
    - *Unlike every training photo*: its distance to the nearest training photo, in standardised measurement space, is above the 99th percentile of the training photos' own nearest-neighbour distances. This catches other crops, cameras, lighting or backgrounds, but not every problem.
    - *Uncertain*: the top probability is below 60%.
    - *In the training collection*: the photo, or an identical one, was used for training. A correct answer then proves nothing.
  - **advice**:
    - If someone has written advice for that class on the *Photo collections* tab, it is shown and labelled as such.
    - Otherwise only general guidance appears: for a disease class, *confirm with a local agricultural extension officer or plant pathologist before treating; do not apply pesticides on the basis of this prediction alone*; for a class named "healthy", a reminder to keep checking.
    - When no leaf was found or the photo is unlike every training photo, no advice is shown at all.
    - **The platform never invents treatments.**

## Results

### Real photos: PlantVillage tomato (sample)

The full result is in `docs/data/crop-health-plantvillage-tomato-sample.json`.

- **Data:** 685 photos in five classes: bacterial spot (127), early blight (125), late blight (141), Septoria leaf spot (90) and healthy (202), about one-sixteenth of each class folder. Grouped into 614 leaves with `leaf-map.json`.
- **Setup:** 5 folds × 5 repeats, seed 1, image size 128.
- **Run time:** 62 s on the development machine.

| Model | Macro F1 (mean ± corrected 95% CI) | Accuracy | Against gradient boosting (Holm) | Fitted size |
| --- | --- | --- | --- | --- |
| Gradient boosting (histogram), reference | 0.829 ± 0.040 | 0.849 ± 0.036 | – | 1.3 MB |
| Support vector machine | 0.819 ± 0.032 | 0.842 ± 0.029 | no significant difference (p = 0.59) | 179 kB |
| Random forest | 0.801 ± 0.042 | 0.827 ± 0.038 | no significant difference (p = 0.27) | 3.0 MB |
| Logistic regression | 0.787 ± 0.044 | 0.811 ± 0.040 | no significant difference (p = 0.20) | 6 kB |
| K-nearest neighbours | 0.770 ± 0.038 | 0.802 ± 0.031 | gradient boosting better (p = 0.041) | 256 kB |
| Majority class (baseline) | 0.091 | 0.295 | gradient boosting better (p < 0.001) | 4 kB |

What this shows:

- **Per class:**
  - Healthy leaves are recognised almost always (recall 0.985).
  - Early blight and Septoria leaf spot are the hardest (recall 0.70 and 0.67). Early blight is most often confused with late blight.
- **Which measurements matter:** colour (0.32 drop in macro F1 when shuffled), then texture (0.26). Lesion shares (0.06) and leaf shape (0.02) add little on their own.
- **Groups made little difference on this sample** (0.837 without groups, 0.829 with). Only 140 of the 685 photos share a leaf with another photo here. With more photos per class, duplicates become more common.

How to read these numbers:

- **Hand-crafted features reach about 0.83 macro F1** on five tomato classes, with a few hundred lab photos. Published deep networks report well above 0.95 on the full PlantVillage set.
- **PlantVillage photos are taken on a plain background in a lab.** Mohanty et al. (2016) reported that their deep models' accuracy fell sharply on photos taken in other conditions.
- **Expect the same here.** Field photos need a collection of field photos, labelled by someone who can identify the diseases.

### Synthetic sample

On the drawn leaves (5 × 5 folds, grouped), random forest reaches 0.998 macro F1, gradient boosting 0.978, logistic regression 0.975, SVM 0.952 and k-nearest neighbours 0.931. This only shows that the pipeline works: the drawn symptoms are much easier to tell apart than real ones.

## Deep models (Phase 7f)

`analysis:leaf_deep` compares deep networks with the hand-crafted measurements on **the same seeded folds** (whole
leaves on one side), with the same metrics and corrected resampled t-tests as above.

| Approach | What is trained in each fold |
| --- | --- |
| Measurements + gradient boosting / SVM | The Phase 6b reference: a classifier on the 58 measurements |
| CNN from scratch | Four convolution blocks (32, 64, 128, 128 filters), global pooling, dropout; 96 px photos, random flips and quarter turns, Adam, early stopping |
| ResNet-18, frozen | Nothing in the network: each 224 px photo becomes a 512-value ImageNet embedding once; a logistic regression is trained on it |
| EfficientNet-B0, frozen | The same with a 1,280-value embedding |
| ResNet-18, last stage fine-tuned | The last residual stage (layer4, 8.4 M weights) and a new output layer; earlier layers frozen and computed once |
| EfficientNet-B0, last blocks fine-tuned | Its last two blocks (1.1 M weights) and a new output layer |

- **Optional install:** `uv sync --group deep` (PyTorch and torchvision, CPU only). Without it the deep approaches
  are *needs integration* and greyed out.
- **Weights:** torchvision's ImageNet weights, downloaded once from download.pytorch.org (`resnet18-f37072fd.pth`,
  45 MB; `efficientnet_b0_rwightman-7f5810bc.pth`, 21 MB). The file names, which contain a hash of the contents,
  are recorded in every result.
- **No leakage:** the embeddings and frozen layers do not use labels, so they are computed once for all photos;
  everything that learns from labels is trained inside the training fold, and early stopping uses a seeded 15% of
  the training fold (whole leaves), never the test fold.
- **Reproducible:** one CPU thread, PyTorch's deterministic algorithms and seeded generators; the frozen approaches
  repeat exactly (tested), the trained ones on the same machine and library versions.
- **Command line:** `uv run smartagri plugins run analysis:leaf_deep --params <file> --out results\leaf-deep`, with
  `images` pointing to the ZIP as in `docs/data/samples/crop-health-synthetic.json`.

### Results: PlantVillage tomato sample (real photos)

The same 685 photos and 614 leaves as above, 5 folds × 2 repeats, seed 1. Run time 66 minutes on the 2-core
development machine. Full result: `docs/data/leaf-deep-plantvillage-tomato.json`.

| Approach | Macro F1 | Accuracy | Against fine-tuned ResNet-18 (Holm) | Time per photo | Trained size |
| --- | --- | --- | --- | --- | --- |
| ResNet-18, last stage fine-tuned (reference) | 0.934 ± 0.022 | 0.942 | – | 47 ms | 32 MB |
| EfficientNet-B0, last blocks fine-tuned | 0.919 ± 0.025 | 0.930 | no significant difference (p = 0.56) | 44 ms | 4.4 MB |
| EfficientNet-B0, frozen + logistic regression | 0.910 ± 0.054 | 0.922 | no significant difference (p = 0.56) | 42 ms | 56 kB |
| ResNet-18, frozen + logistic regression | 0.873 ± 0.027 | 0.887 | fine-tuned better (p = 0.003) | 41 ms | 23 kB |
| CNN from scratch | 0.853 ± 0.065 | 0.868 | no significant difference (p = 0.073) | 6 ms | 955 kB |
| Measurements + gradient boosting | 0.822 ± 0.046 | 0.843 | fine-tuned better (p < 0.001) | 0.1 ms + measuring | 1.3 MB |
| Measurements + SVM | 0.822 ± 0.050 | 0.845 | fine-tuned better (p = 0.001) | 0.05 ms + measuring | 179 kB |

Time per photo is on one CPU thread and includes the frozen network where one is used (about 41 ms for either
network at 224 px). A pretrained approach also needs the network itself on the device: 11.7 M weights (45 MB) for
ResNet-18, 5.3 M (21 MB) for EfficientNet-B0. Training times per fold were measured while other jobs shared the
machine, so they are not reported as benchmarks (the result file has them).

Recall per class (out of fold, first repetition):

| Approach | Bacterial spot | Early blight | Late blight | Septoria leaf spot | Healthy |
| --- | --- | --- | --- | --- | --- |
| ResNet-18, fine-tuned | 0.98 | 0.85 | 0.94 | 0.89 | 1.00 |
| EfficientNet-B0, frozen | 0.96 | 0.82 | 0.91 | 0.87 | 1.00 |
| CNN from scratch | 0.90 | 0.83 | 0.67 | 0.89 | 0.96 |
| Measurements + gradient boosting | 0.89 | 0.70 | 0.79 | 0.67 | 0.99 |

What this shows:

- **Pretrained networks beat the hand-crafted measurements clearly:** +0.11 macro F1 for the fine-tuned ResNet-18
  (0.934 against 0.822), significant against both measurement models.
- **A frozen EfficientNet-B0 with a logistic regression gets most of the way** (0.910) with a 56 kB trained part and
  no training of the network, which matters for the edge: only the head changes per farm.
- **Fine-tuning helps ResNet-18 significantly** (0.873 → 0.934), EfficientNet-B0 less (0.910 → 0.919, not
  significant).
- **A CNN from scratch on about 470 training photos** (each training fold minus its early-stopping share) reaches 0.853, between the measurements and the pretrained networks,
  and varies most between folds (± 0.065): there are too few photos to learn good features from zero.
- **Early blight remains the hardest class** for every approach; the fine-tuned ResNet-18 confuses it with late
  blight in 6 of 125 photos.
- **The same caution applies:** these are lab photos on plain backgrounds. Mohanty et al. (2016) reported large drops
  for deep models on field photos; a field collection is needed to know how these approaches fare outdoors.

## Honest limits

- **Not a diagnosis.** The model only separates the classes it was trained on. A disease that is not in the collection is still given one of the known classes, sometimes with high probability. The "unlike every training photo" check catches some of these cases, not all.
- **Labels.** The labels are as good as whoever assigned them. A wrong label is learned.
- **Segmentation** needs a fairly plain background. On cluttered field photos the measurements describe the scene, not the leaf.
- **No tuning.** As in the ML lab, there is no hyperparameter tuning; the deep models use the defaults below.
- **Saved versions and diagnosis use the measurements.** The deep models are compared, not yet saved as versions.
- **YOLO (object detection) stays planned.** Training a detector needs photos with a box drawn around every pest or
  lesion, and the project has no such annotated collection yet.

## References

- Hughes, D. P. & Salathé, M. (2015). An open access repository of images on plant health to enable the development of mobile disease diagnostics. *arXiv:1511.08060*.
- Mohanty, S. P., Hughes, D. P. & Salathé, M. (2016). Using deep learning for image-based plant disease detection. *Frontiers in Plant Science* 7, 1419.
- Ojala, T., Pietikäinen, M. & Mäenpää, T. (2002). Multiresolution gray-scale and rotation invariant texture classification with local binary patterns. *IEEE TPAMI* 24, 971–987.
- Haralick, R. M., Shanmugam, K. & Dinstein, I. (1973). Textural features for image classification. *IEEE Trans. Syst. Man Cybern.* 3, 610–621.
- Otsu, N. (1979). A threshold selection method from gray-level histograms. *IEEE Trans. Syst. Man Cybern.* 9, 62–66.
- Nadeau, C. & Bengio, Y. (2003). Inference for the generalization error. *Machine Learning* 52, 239–281.
- He, K., Zhang, X., Ren, S. & Sun, J. (2016). Deep residual learning for image recognition. *CVPR 2016*.
- Tan, M. & Le, Q. V. (2019). EfficientNet: rethinking model scaling for convolutional neural networks. *ICML 2019*.
- Deng, J. et al. (2009). ImageNet: a large-scale hierarchical image database. *CVPR 2009*.
