#!/usr/bin/env python3
"""
Local tag suggestion model - run it on a real Downloads folder
================================================================
Pipeline (same as the Colab notebook):
  1. read files (.txt .md .csv .pdf .docx)
  2. clean the text
  3. TF-IDF keyword extraction (scikit-learn)
  4. zero-shot classification (facebook/bart-large-mnli) in three input modes:
        keywords | text | hybrid
Nothing is uploaded anywhere. The only network use is the one-time download of the model
from Hugging Face (about 1.6 GB) the first time it runs; after that it works offline.

SAFETY - this script never changes the files it scans
  * Every scanned file is opened read-only. Nothing is edited, moved, renamed or deleted.
  * It writes only its own result files, into a separate output folder that can never be inside
    the scanned folder. It never overwrites an existing file unless you pass --overwrite or --resume.
  * Before and after a run it compares size and modified-time of every file in the scanned folder
    and prints a check result, so you can see that nothing was touched.
  * The model download goes to the normal Hugging Face cache (~/.cache/huggingface). Delete that
    folder afterwards if you want the disk space back.

STEP 0  install (once)
    pip install scikit-learn transformers torch pypdf python-docx

STEP 1  classify the folder (default: your Downloads folder; hybrid mode)
    python downloads_classifier.py run
    python downloads_classifier.py run --modes keywords text hybrid      # all three modes (slower)
    python downloads_classifier.py run --folder "D:/Some/Other/Folder" --max-files 150
    python downloads_classifier.py run --dry-run                          # quick test, NO model download, results meaningless

STEP 2  label the files by hand
    The results are saved in the output folder shown at the end of the run (default:
    classifier_output, next to this script). Open downloads_results.csv in Excel. In the column  true_label  type the correct category
    for each file:  Academic, Finance, Work, Personal or Legal.
    Leave it blank (or write Skip) for files that fit none of the five. Save as CSV.

STEP 3  score the predictions
    python downloads_classifier.py evaluate downloads_results.csv

STEP 4  make a file that is safe to share (no file names, no keywords, no text)
    python downloads_classifier.py share downloads_results.csv
    -> send the *_shareable.csv and the *_evaluation_summary.txt (both in the output folder) to your group.
"""
import argparse
import csv
import hashlib
import json
import platform
import random
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

DEFAULT_LABELS = ["Academic", "Finance", "Work", "Personal", "Legal"]
MODEL = "facebook/bart-large-mnli"
TEMPLATE = "This document is about {}."
TEXT_EXTS = {".txt", ".md", ".csv"}
SUPPORTED = TEXT_EXTS | {".pdf", ".docx"}
MODES = ["keywords", "text", "hybrid"]
MAX_CHARS = 50_000
MAX_PAGES = 25
MAX_BYTES = 25 * 1024 * 1024          # skip files larger than 25 MB
MIN_CHARS = 30                        # skip files with almost no text
RESULTS_CSV = "downloads_results.csv"


# ----------------------------------------------------------------------------- reading files
def extract_text(path: Path, max_chars: int = MAX_CHARS) -> str:
    """Plain text from a supported file ('' if unreadable or image-only)."""
    ext = path.suffix.lower()
    try:
        if ext in TEXT_EXTS:
            with open(path, "rb") as fh:                       # read-only
                text = fh.read(MAX_BYTES).decode("utf-8", errors="ignore")
        elif ext == ".pdf":
            from pypdf import PdfReader
            parts, total = [], 0
            with open(path, "rb") as fh:                       # read-only
                for page in PdfReader(fh).pages[:MAX_PAGES]:
                    chunk = page.extract_text() or ""
                    parts.append(chunk)
                    total += len(chunk)
                    if total >= max_chars:
                        break
            text = " ".join(parts)
        elif ext == ".docx":
            from docx import Document
            with open(path, "rb") as fh:                       # read-only
                text = " ".join(p.text for p in Document(fh).paragraphs)
        else:
            return ""
    except Exception:
        return ""
    return " ".join(text.split())[:max_chars]


def collect_files(folder: Path, recursive: bool):
    it = folder.rglob("*") if recursive else folder.glob("*")
    out = []
    for p in it:
        try:
            if p.is_file() and p.suffix.lower() in SUPPORTED and 0 < p.stat().st_size <= MAX_BYTES:
                out.append(p)
        except OSError:
            continue
    return sorted(out)


def load_stopwords(extra_path=None):
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
    words = set(ENGLISH_STOP_WORDS)
    if extra_path:
        lines = Path(extra_path).read_text(encoding="utf-8").splitlines()
        words |= {w.strip().lower() for w in lines if w.strip()}
    return words


# ----------------------------------------------------------------------------- TF-IDF
def tfidf_keywords(texts, stopwords, top_k=10, ngram_range=(1, 2)):
    from sklearn.feature_extraction.text import TfidfVectorizer
    n = len(texts)
    vec = TfidfVectorizer(
        lowercase=True,
        stop_words=sorted(stopwords),
        token_pattern=r"(?u)\b[^\W\d_]{3,}\b",
        ngram_range=ngram_range,
        sublinear_tf=True,
        max_df=0.9 if n >= 5 else 1.0,
    )
    try:
        matrix = vec.fit_transform(texts)
    except ValueError:
        return [[] for _ in texts]
    terms = vec.get_feature_names_out()
    result = []
    for i in range(n):
        row = matrix.getrow(i)
        order = row.data.argsort()[::-1][:top_k]
        result.append([terms[j] for j in row.indices[order]])
    return result


def build_input(text, keywords, mode="hybrid", max_chars=1000):
    kw = ", ".join(keywords)
    if mode == "keywords":
        return kw
    if mode == "text":
        return text[:max_chars]
    return f"Keywords: {kw}. {text[:max_chars]}".strip()


# ----------------------------------------------------------------------------- classifiers
class ZeroShotLabeler:
    def __init__(self, labels, model=MODEL, template=TEMPLATE):
        try:
            from transformers import pipeline
        except ImportError:
            sys.exit("Missing packages. Run:  pip install scikit-learn transformers torch pypdf python-docx")
        try:
            import torch
            device = 0 if torch.cuda.is_available() else -1
        except ImportError:
            sys.exit("PyTorch is missing. Run:  pip install torch")
        print("Loading the model (first run downloads about 1.6 GB)...")
        print("Using", "GPU" if device == 0 else "CPU")
        self.pipe = pipeline("zero-shot-classification", model=model, device=device)
        self.labels, self.template = labels, template

    def predict(self, text):
        if not text.strip():
            return "unclassified", 0.0, "", 0.0
        out = self.pipe(text, candidate_labels=self.labels, hypothesis_template=self.template, multi_label=False)
        ranked = list(zip(out["labels"], out["scores"]))
        (l1, s1), (l2, s2) = ranked[0], (ranked[1] if len(ranked) > 1 else ("", 0.0))
        return l1, float(s1), l2, float(s2)


class DummyLabeler:
    """Only for --dry-run: checks the install and the file handling without downloading the model."""
    def __init__(self, labels):
        self.labels = labels

    def predict(self, text):
        h = int(hashlib.md5(text.encode("utf-8", "ignore")).hexdigest(), 16)
        a, b = self.labels[h % len(self.labels)], self.labels[(h // 7) % len(self.labels)]
        return a, 0.5, b if b != a else self.labels[(h + 1) % len(self.labels)], 0.2


# ----------------------------------------------------------------------------- safe output + integrity check
def is_inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def choose_out_dir(requested, scanned: Path) -> Path:
    """Output folder that is never inside the scanned folder."""
    if requested:
        d = Path(requested).expanduser()
        if is_inside(d, scanned):
            sys.exit(f"Refusing to write results inside the scanned folder ({scanned}). Choose another --out-dir.")
        return d
    d = Path(__file__).resolve().parent / "classifier_output"
    if is_inside(d, scanned):
        docs = Path.home() / "Documents"
        d = (docs if docs.is_dir() else Path.home()) / "classifier_output"
        if is_inside(d, scanned):
            sys.exit("Could not find a safe place for the results. Use --out-dir with a folder outside the scanned folder.")
    return d


def guard_write(path: Path, allow: bool):
    """Never replace an existing file unless the user asked for it."""
    if path.exists() and not allow:
        sys.exit(f"{path} already exists. Nothing was changed. Rename or move it, or add --overwrite.")


def snapshot(folder: Path, recursive: bool):
    """size + modified-time of every file in the scanned folder (read-only stat calls)."""
    snap = {}
    it = folder.rglob("*") if recursive else folder.glob("*")
    for p in it:
        try:
            if p.is_file():
                st = p.stat()
                snap[str(p)] = (st.st_size, st.st_mtime_ns)
        except OSError:
            continue
    return snap


def integrity_report(before, after):
    changed = [p for p in before if p in after and before[p] != after[p]]
    deleted = [p for p in before if p not in after]
    new = [p for p in after if p not in before]
    ok = not (changed or deleted or new)
    print("\nINTEGRITY CHECK of the scanned folder (size + modified time, " + f"{len(before)} files):")
    if ok:
        print("  OK - no file was changed, added or removed.")
    else:
        print(f"  changed: {len(changed)}   removed: {len(deleted)}   added: {len(new)}")
        print("  This script does not write to the scanned folder. Such changes come from other programs,")
        print("  for example a browser that is still downloading a file. First few:")
        for p in (changed + deleted + new)[:5]:
            print("   -", p)
    return {"ok": ok, "files_checked": len(before), "changed": len(changed), "removed": len(deleted), "added": len(new)}


# ----------------------------------------------------------------------------- RUN
def cmd_run(args):
    folder = Path(args.folder).expanduser() if args.folder else Path.home() / "Downloads"
    if not folder.is_dir():
        sys.exit(f"Folder not found: {folder}")
    out_dir = choose_out_dir(args.out_dir, folder)
    out_csv = out_dir / (args.out or ("dry_run_results.csv" if args.dry_run else RESULTS_CSV))
    info_path = out_dir / (out_csv.stem + "_run_info.json")
    guard_write(out_csv, args.resume or args.overwrite)
    guard_write(info_path, args.resume or args.overwrite)
    out_dir.mkdir(parents=True, exist_ok=True)
    labels = args.labels
    modes = args.modes

    print(f"Folder: {folder}   (recursive: {args.recursive})   -  files here are only READ, never changed")
    print(f"Results go to: {out_dir}")
    before = snapshot(folder, args.recursive)
    files = collect_files(folder, args.recursive)
    print(f"Found {len(files)} supported files ({', '.join(sorted(SUPPORTED))}).")
    if not files:
        sys.exit("Nothing to do.")

    stats = {"found": len(files), "unreadable_or_empty": 0, "duplicates_removed": 0}
    kept, seen = [], set()
    for i, p in enumerate(files, 1):
        text = extract_text(p)
        if len(text) < MIN_CHARS:
            stats["unreadable_or_empty"] += 1
            continue
        h = hashlib.md5(text.encode("utf-8", "ignore")).hexdigest()
        if h in seen and not args.keep_duplicates:
            stats["duplicates_removed"] += 1
            continue
        seen.add(h)
        kept.append((p, text))
        if i % 50 == 0:
            print(f"  read {i}/{len(files)}")
    print(f"Readable and unique: {len(kept)}  (skipped {stats['unreadable_or_empty']} empty/unreadable "
          f"or image-only, {stats['duplicates_removed']} duplicates)")
    if not kept:
        sys.exit("No readable files found.")

    if len(kept) > args.max_files:
        random.Random(args.seed).shuffle(kept)
        kept = sorted(kept[:args.max_files], key=lambda x: str(x[0]))
        print(f"Sampled {args.max_files} files at random (seed {args.seed}). Use --max-files to change.")
    stats["classified"] = len(kept)

    paths = [p for p, _ in kept]
    texts = [t for _, t in kept]
    kws = tfidf_keywords(texts, load_stopwords(args.stopwords), args.top_k)

    # resume: keep rows already classified for all requested modes
    done = {}
    if args.resume and out_csv.exists():
        with open(out_csv, newline="", encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                if all(r.get(f"{m}_label") for m in modes):
                    done[r["file"]] = r
        print(f"Resuming: {len(done)} files already done.")

    labeler = DummyLabeler(labels) if args.dry_run else ZeroShotLabeler(labels)
    fields = ["file", "ext", "chars", "keywords", "true_label"]
    for m in modes:
        fields += [f"{m}_label", f"{m}_score", f"{m}_runner_up", f"{m}_runner_up_score"]
    rows, t0 = [], time.time()

    def save():
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    for i, (p, text, k) in enumerate(zip(paths, texts, kws), 1):
        rel = str(p.relative_to(folder))
        if rel in done:
            rows.append(done[rel])
            continue
        row = {"file": rel, "ext": p.suffix.lower(), "chars": len(text), "keywords": "; ".join(k), "true_label": ""}
        for m in modes:
            lab, sc, rl, rs = labeler.predict(build_input(text, k, m))
            row.update({f"{m}_label": lab, f"{m}_score": round(sc, 3), f"{m}_runner_up": rl, f"{m}_runner_up_score": round(rs, 3)})
        rows.append(row)
        elapsed = time.time() - t0
        eta = elapsed / max(1, len([r for r in rows if r["file"] not in done])) * (len(paths) - i)
        print(f"[{i}/{len(paths)}] {rel[:60]} -> {row[f'{modes[-1]}_label']}   (about {eta/60:.1f} min left)")
        if i % 10 == 0:
            save()
    save()

    info = {
        "date": datetime.now().isoformat(timespec="seconds"), "folder_used": "(local Downloads folder)" if not args.folder else "(custom folder)",
        "model": MODEL if not args.dry_run else "DRY RUN (dummy classifier)", "template": TEMPLATE, "labels": labels, "modes": modes,
        "top_k_keywords": args.top_k, "seed": args.seed, "max_files": args.max_files, "recursive": args.recursive,
        "file_counts": stats, "extensions": dict(Counter(p.suffix.lower() for p in paths)),
        "python": platform.python_version(), "os": platform.platform(),
    }
    info["integrity_check"] = integrity_report(before, snapshot(folder, args.recursive))
    info_path.write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"\nSaved {len(rows)} rows to {out_csv}")
    print("NEXT: open it in Excel, fill the  true_label  column, save as CSV, then run:")
    print(f'      python {Path(sys.argv[0]).name} evaluate "{out_csv}"')


# ----------------------------------------------------------------------------- EVALUATE
def load_labeled(path, labels):
    lab_map = {l.lower(): l for l in labels}
    rows, skipped, invalid = [], 0, Counter()
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            t = (r.get("true_label") or "").strip()
            if not t or t.lower() == "skip":
                skipped += 1
                continue
            if t.lower() not in lab_map:
                invalid[t] += 1
                continue
            r["true_label"] = lab_map[t.lower()]
            rows.append(r)
    return rows, skipped, invalid


def prf(y_true, y_pred, labels):
    out = {}
    for c in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == c and p == c)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != c and p == c)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == c and p != c)
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * pr * rc / (pr + rc) if pr + rc else 0.0
        out[c] = (pr, rc, f1, sum(1 for t in y_true if t == c))
    return out


def cmd_evaluate(args):
    labels = args.labels
    base = Path(args.results_csv).resolve()
    stem = base.stem
    summary_path = base.parent / f"{stem}_evaluation_summary.txt"
    cm_paths = {m: base.parent / f"{stem}_confusion_{m}.csv" for m in MODES}
    guard_write(summary_path, args.overwrite)
    for m in MODES:
        if f"{m}_label" in open(base, encoding="utf-8-sig").readline():
            guard_write(cm_paths[m], args.overwrite)
    rows, skipped, invalid = load_labeled(args.results_csv, labels)
    if not rows:
        sys.exit("No labeled rows found. Fill the true_label column first (Academic, Finance, Work, Personal, Legal).")
    modes = [m for m in MODES if f"{m}_label" in rows[0]]
    lines = []

    def out(s=""):
        print(s)
        lines.append(s)

    out(f"Labeled files used: {len(rows)}   |   left blank or Skip: {skipped}   |   invalid labels ignored: {sum(invalid.values())}")
    if invalid:
        out(f"  invalid values: {dict(invalid)}")
    out("True label counts: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(r['true_label'] for r in rows).items())))
    out("File types: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(r['ext'] for r in rows).items())))
    out()
    summary = []
    for m in modes:
        y_true = [r["true_label"] for r in rows]
        y_pred = [r[f"{m}_label"] for r in rows]
        y_run = [r[f"{m}_runner_up"] for r in rows]
        n = len(rows)
        acc = sum(t == p for t, p in zip(y_true, y_pred)) / n
        top2 = sum(t in (p, q) for t, p, q in zip(y_true, y_pred, y_run)) / n
        m_prf = prf(y_true, y_pred, labels)
        present = [c for c in labels if m_prf[c][3] > 0 or c in y_pred]   # same convention as scikit-learn's report
        macro = sum(m_prf[c][2] for c in present) / len(present) if present else 0.0
        summary.append((m, acc, macro, top2))
        out(f"=== mode: {m} ===")
        out(f"accuracy {acc:.3f}   macro-F1 {macro:.3f}   top-2 accuracy {top2:.3f}   (n={n})")
        out(f"{'category':10s} {'precision':>9s} {'recall':>7s} {'F1':>6s} {'support':>8s} {'predicted':>10s}")
        for c in labels:
            p_, r_, f_, s_ = m_prf[c]
            out(f"{c:10s} {p_:9.2f} {r_:7.2f} {f_:6.2f} {s_:8d} {sum(1 for x in y_pred if x == c):10d}")
        out("confusion matrix (rows = true, columns = predicted)")
        out(" " * 10 + " ".join(f"{c[:8]:>8s}" for c in labels))
        cm_rows = []
        for t in labels:
            counts = [sum(1 for a, b in zip(y_true, y_pred) if a == t and b == p) for p in labels]
            cm_rows.append([t] + counts)
            out(f"{t:10s}" + " ".join(f"{x:8d}" for x in counts))
        with open(cm_paths[m], "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["true\\predicted"] + labels)
            w.writerows(cm_rows)
        wrong = [r for r in rows if r[f"{m}_label"] != r["true_label"]]
        if wrong:
            try:
                cs = sum(float(r[f"{m}_score"]) for r in rows if r[f"{m}_label"] == r["true_label"]) / max(1, n - len(wrong))
                ws = sum(float(r[f"{m}_score"]) for r in wrong) / len(wrong)
                out(f"mean top-label score: correct {cs:.2f}  |  wrong {ws:.2f}")
            except (ValueError, KeyError):
                pass
        out()
    # by file type for the last mode
    last = modes[-1]
    out(f"=== accuracy by file type (mode: {last}) ===")
    for ext, grp in sorted(Counter(r["ext"] for r in rows).items()):
        sub = [r for r in rows if r["ext"] == ext]
        a = sum(r[f"{last}_label"] == r["true_label"] for r in sub) / len(sub)
        out(f"{ext:6s} n={len(sub):4d}  accuracy {a:.3f}")
    out()
    out("mode summary:  " + "  |  ".join(f"{m}: acc {a:.3f}, macro-F1 {f:.3f}, top-2 {t:.3f}" for m, a, f, t in summary))
    summary_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nSaved {summary_path.name} and {stem}_confusion_<mode>.csv in {base.parent}")


# ----------------------------------------------------------------------------- SHARE
def cmd_share(args):
    base = Path(args.results_csv).resolve()
    out = base.parent / f"{base.stem}_shareable.csv"
    guard_write(out, args.overwrite)
    with open(args.results_csv, newline="", encoding="utf-8-sig") as fh:
        rdr = csv.DictReader(fh)
        rows = list(rdr)
        cols = [c for c in rdr.fieldnames if c not in ("file", "keywords")]
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["id"] + cols)
        for i, r in enumerate(rows, 1):
            w.writerow([f"file_{i:04d}"] + [r.get(c, "") for c in cols])
    print(f"Saved {out} with {len(rows)} rows: no file names, no keywords, no text.")
    print("Open it once and check that nothing private remains before sending it.")


# ----------------------------------------------------------------------------- main
def main():
    if len(sys.argv) == 1:
        sys.argv.append("run")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="classify the files in a folder (default: Downloads)")
    r.add_argument("--folder", help="folder to scan (default: ~/Downloads)")
    r.add_argument("--recursive", action="store_true", help="include sub-folders")
    r.add_argument("--modes", nargs="+", choices=MODES, default=["hybrid"], help="input modes (default: hybrid)")
    r.add_argument("--max-files", type=int, default=200, help="random sample size if more files exist (default 200)")
    r.add_argument("--seed", type=int, default=30)
    r.add_argument("--top-k", type=int, default=10, help="TF-IDF keywords per file")
    r.add_argument("--labels", nargs="+", default=DEFAULT_LABELS)
    r.add_argument("--stopwords", help="optional extra stopword file, one word per line")
    r.add_argument("--keep-duplicates", action="store_true", help="do not remove files with identical text")
    r.add_argument("--resume", action="store_true", help="skip files already in the output CSV")
    r.add_argument("--dry-run", action="store_true", help="test run without the model (results are meaningless)")
    r.add_argument("--out", help=f"output CSV file name (default {RESULTS_CSV})")
    r.add_argument("--out-dir", help="folder for the results (default: classifier_output next to this script; never inside the scanned folder)")
    r.add_argument("--overwrite", action="store_true", help="allow replacing an existing results file of this script")
    r.set_defaults(func=cmd_run)

    e = sub.add_parser("evaluate", help="score predictions against your true_label column")
    e.add_argument("results_csv")
    e.add_argument("--labels", nargs="+", default=DEFAULT_LABELS)
    e.add_argument("--overwrite", action="store_true", help="allow replacing this script's earlier evaluation files")
    e.set_defaults(func=cmd_evaluate)

    s = sub.add_parser("share", help="write shareable_results.csv without file names or keywords")
    s.add_argument("results_csv")
    s.add_argument("--overwrite", action="store_true", help="allow replacing an earlier shareable file")
    s.set_defaults(func=cmd_share)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
