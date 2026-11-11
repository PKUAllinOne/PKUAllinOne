"""限量抓取显式来源；不递归、不访问登录服务、不下载附件。"""
import argparse
import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen


def collect(urls, output, delay=1.0):
    if not 1 <= len(urls) <= 10 or delay < 1:
        raise ValueError("每批限 1–10 个地址，请求间隔至少 1 秒")
    for url in urls:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.netloc != "dean.pku.edu.cn"
                or parsed.path not in {"/web/student_info.php", "/web/rules_info.php"}):
            raise ValueError("仅支持教务部公开学生页及规章页")
    output.mkdir(parents=True, exist_ok=True)
    failures = 0
    with (output / "crawl_log.jsonl").open("a", encoding="utf-8") as log:
        for index, url in enumerate(dict.fromkeys(urls)):
            if index:
                time.sleep(delay)
            now = datetime.now(timezone(timedelta(hours=8))).isoformat()
            record = {"url": url, "fetched_at": now, "status": "failed", "saved_path": "",
                          "content_hash": "", "note": ""}
            try:
                with urlopen(url, timeout=20) as response:
                    if response.url != url or response.headers.get_content_type() != "text/html":
                        raise ValueError("重定向或非 HTML 响应，停止处理")
                    raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ValueError("页面超过 2 MB 上限")
                digest = hashlib.sha256(raw).hexdigest()
                name = hashlib.sha256(url.encode()).hexdigest()[:16] + "-" + digest[:12]
                path = output / f"{name}.html"
                path.write_bytes(raw)
                record.update(status="success", saved_path=path.as_posix(),
                              content_hash="sha256:" + digest, note="仅采集页面；附件仅登记链接")
            except (OSError, ValueError) as exc:
                failures += 1
                record["note"] = str(exc)
            log.write(json.dumps(record, ensure_ascii=False) + "\n")
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=Path(__file__).with_name("sources.json"))
    parser.add_argument("--output", type=Path, required=True, help="新的抓取批次目录")
    args = parser.parse_args()
    raise SystemExit(bool(collect(json.loads(args.sources.read_text("utf-8")), args.output)))
