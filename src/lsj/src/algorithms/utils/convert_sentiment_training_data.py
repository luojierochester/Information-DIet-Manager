# -*- coding: utf-8 -*-  # 防止中文乱码

import errno
import os
import secrets
from pathlib import Path

import pandas as pd

label_map = {
    "开心": "Positive",
    "生气": "Negative",
    "伤心": "Negative",
    "厌恶": "Negative",
    "惊讶": "Positive",
    "平静": "Neutral",
    "关心": "Neutral",
    "疑问": "Neutral",
}

_BASE_DIR = Path(__file__).resolve().parent
DEFAULT_INPUT_CSV_PATH = _BASE_DIR.parents[1] / "training_data" / "sentiment_training_data.csv"
DEFAULT_OUTPUT_CSV_PATH = _BASE_DIR.parents[1] / "training_data" / "sentiment_converted_data.csv"


def _fsync_directory(dir_path: Path) -> None:
    """Best-effort fsync of a directory entry on POSIX after atomic rename."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(str(dir_path), flags)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.EBADF, errno.EPERM, errno.EACCES, errno.EROFS):
            raise
    finally:
        os.close(fd)


def _atomic_write_private_text(path: Path, text: str, encoding: str = "utf-8-sig") -> None:
    """Atomically write a private file (0o600 on POSIX) with fsync + dir fsync."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(tmp_path), flags, 0o600)
    try:
        if os.name != "nt":
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
        handle = os.fdopen(fd, "w", encoding=encoding, newline="")
        fd = -1
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        _fsync_directory(path.parent)
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def convert_labels(input_csv_path, output_csv_path):
    """
    读取输入 CSV 文件，提取 text 和 label 两列，
    丢弃空白/缺失文本行并将 label 按映射表转换，过滤掉无效标签，
    最终以原子私密方式保存为新的 CSV 文件。
    """
    df = pd.read_csv(input_csv_path, encoding="utf-8-sig")

    required_columns = {"text", "label"}
    if not required_columns.issubset(df.columns):
        raise ValueError("输入 CSV 文件必须至少包含 'text' 和 'label' 两列。")

    processed_df = df[["text", "label"]].copy()

    # 丢弃缺失/空白 text 行，并去除首尾空白。
    processed_df = processed_df.dropna(subset=["text", "label"])
    processed_df["text"] = processed_df["text"].astype("string").str.strip()
    processed_df = processed_df[processed_df["text"].str.len() > 0].copy()

    # 对 label 列先去首尾空白再映射，不在映射表中的值会变为 NaN。
    processed_df["label"] = processed_df["label"].astype("string").str.strip().map(label_map)
    processed_df = processed_df.dropna(subset=["label"]).reset_index(drop=True)

    output_path = Path(output_csv_path)
    csv_text = processed_df.to_csv(index=False, lineterminator="\n")
    _atomic_write_private_text(output_path, csv_text, encoding="utf-8-sig")

    print(f"处理完成，共保留 {len(processed_df)} 行数据，输出文件已保存至: {output_csv_path}")


if __name__ == "__main__":
    convert_labels(DEFAULT_INPUT_CSV_PATH, DEFAULT_OUTPUT_CSV_PATH)
