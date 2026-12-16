# A Local Tag Suggestion Model for File Management Using TF-IDF and Zero-Shot Classification

Term project for CSE 30 (Natural Language Processing), Saint Louis University, December 2026.

The model reads the content of a file, ranks keywords with TF-IDF, and assigns one of five
categories (Academic, Finance, Legal, Personal, Work) with a zero-shot classification model
(`facebook/bart-large-mnli`). Steps 1 to 4 of the pipeline are implemented here. The ranking and
user-feedback steps (5 and 6) are a design in the paper and are not implemented.

Supported file types: `.txt`, `.md`, `.csv`, `.pdf`, `.docx`.

## Contents

| Path | What it is |
|---|---|
| `notebooks/file_classifier_colab.ipynb` | Google Colab notebook used for the synthetic runs |
| `scripts/downloads_classifier.py` | Desktop script used for the real-notes check. It opens files read-only and writes only to a separate output folder |
| `scripts/gen_dataset_v2.py` | Generator of the 200-file synthetic set (needs the 57-file folder as its first argument) |
| `data/synthetic_57/` | 57 synthetic documents (`my_files.zip`) and ground truth (`truth.csv`) |
| `data/synthetic_200/` | 200 synthetic files (`my_files_v2.zip`), ground truth (`truth.csv`) and a version with extra columns (`truth_v2.csv`) |
| `results/` | Output of each run (keywords, text and hybrid modes) and the evaluation reports |

The synthetic documents were written with AI assistance to exercise the pipeline. They are not
real user files. The real personal notes used in the paper are private and are **not** included.

## Run in Google Colab

1. Open the notebook in Colab and choose Runtime > Change runtime type > T4 GPU.
2. Run the cells from top to bottom. In section 6, upload one of the `.zip` files from `data/`.
3. In section 7, set `MODE` to `keywords`, `text` or `hybrid`, and `TRUTH_CSV` to the matching
   `truth.csv` to get accuracy and per-category scores.

## Run the desktop script on a local folder

```
pip install -r requirements.txt
python scripts/downloads_classifier.py run --folder "path/to/folder" --modes hybrid
python scripts/downloads_classifier.py evaluate downloads_results.csv   # needs a true_label column
python scripts/downloads_classifier.py share downloads_results.csv      # makes a copy without file names or keywords
```

The first run downloads the model (about 1.6 GB). The script never changes the scanned files and
prints a size and modification-time check after each run. Use `--dry-run` to test without the model.

## Settings used in the paper

Model `facebook/bart-large-mnli`; template "This document is about {}."; labels Academic, Finance,
Legal, Personal, Work; top 10 TF-IDF terms (unigrams and bigrams, sublinear tf, max_df 0.9 from five
files); first 1,000 characters of text in the text and hybrid modes; random seed 30.

## Privacy

Run the script on your own files only, and share only aggregate counts or the `_shareable.csv`
output. Do not commit results that contain file names or keywords from personal files.

## Authors

Dela Pena, Karlo Rafael; Eladjoe, Trace Trevor; Ged-ang, Shasta; Mogatas, Kenjhie; Pajara, Paul
Jabez; Rivera, Dheej.
