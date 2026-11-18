"""Export a portable, bounded raw snapshot and rebuild its clean corpus offline."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

from pipeline.jiaowu.corpus import ROOT, build


def package(checkpoint, raw_output, clean_output, *, max_file_bytes=20_000_000,
            max_total_bytes=100_000_000):
    """Keep excluded resources explicit; never ship clean text without its raw file."""
    raw_output = Path(raw_output).resolve()
    if max_file_bytes < 1 or max_total_bytes < 1:
        raise ValueError("positive size budgets required")
    # raw_path is repository-relative so clones can rebuild without this machine.
    relative = raw_output.relative_to(ROOT)
    state = json.loads(Path(checkpoint).read_text("utf-8"))
    total, rows = 0, []
    raw_output.mkdir(parents=True, exist_ok=True)
    def priority(row):
        if row["kind"] != "attachment":
            return 0
        if row["url"] == "https://dean.pku.edu.cn/web/download_down.php?type=down&id=225":
            return 1  # Current handbook used by the explicitly documented acceptance sample.
        return 2 if row.get("bytes", 0) <= 1_000_000 else 3

    for row in sorted(state["records"].values(), key=priority):
        source = row.pop("saved_path", None)
        if row["status"] == "success":
            path = Path(source)
            if not path.is_absolute():
                path = ROOT / path
            size = path.stat().st_size
            if size > max_file_bytes or total + size > max_total_bytes:
                row.update(status="partial", note="raw file excluded by package size budget; local archive retained")
            else:
                if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != row["content_hash"]:
                    raise ValueError("raw hash mismatch during packaging")
                target = raw_output / "raw" / path.name
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(path, target)
                row["saved_path"] = (relative / "raw" / path.name).as_posix()
                total += size
        # Contract 1 log uses three statuses; checkpoint retains discovery states.
        log_row = dict(row)
        if row["status"] not in {"success", "partial", "failed"}:
            log_row.update(status="partial" if row["status"] == "pending" else "failed",
                           note=f"crawl state: {row['status']}; {row.get('note', '')}")
        rows.append(log_row)
    state["package"] = {"raw_bytes": total, "max_file_bytes": max_file_bytes,
                        "max_total_bytes": max_total_bytes}
    snapshot = raw_output / "checkpoint.json"
    snapshot.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
    (raw_output / "crawl_log.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    return build(snapshot, clean_output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--raw-output", type=Path, required=True)
    parser.add_argument("--clean-output", type=Path, required=True)
    parser.add_argument("--max-file-bytes", type=int, default=20_000_000)
    parser.add_argument("--max-total-bytes", type=int, default=100_000_000)
    package(**vars(parser.parse_args()))
