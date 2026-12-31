"""大结果按块写入进程私有临时文件。仅反序列化本对象写入的内容。"""

from __future__ import annotations

import pickle
import tempfile
from itertools import islice
from threading import Lock

CELL_LIMIT = 200_000
ROW_LIMIT = 16_000


class RowStore:
    """收集阶段只追加。finish 后可重复顺序导出，切片预览只读所需块。"""

    def __init__(self, width):
        self.limit = min(ROW_LIMIT, max(1, CELL_LIMIT // max(1, width)))
        self.block = min(2048, self.limit)
        self.buffer = []
        self.count = 0
        self.file = None
        self.offsets = []
        self.lock = Lock()
        self.keep = None

    def append(self, row):
        self.buffer.append(row)
        self.count += 1
        if self.file is None and self.count > self.limit:
            self.file = tempfile.TemporaryFile(mode="w+b")
        if self.file is not None and len(self.buffer) >= self.block:
            self._flush()

    def _flush(self):
        if self.buffer:
            self.offsets.append(self.file.tell())
            pickle.dump(self.buffer, self.file, protocol=5)
            self.buffer = []

    def finish(self, keep=None):
        self.keep = keep
        if self.file is None:
            return self.buffer if keep is None else [[r[i] for i in keep] for r in self.buffer]
        self._flush()
        self.file.flush()
        return self

    def __len__(self):
        return self.count

    def __iter__(self):
        for offset in self.offsets:
            with self.lock:
                self.file.seek(offset)
                block = pickle.load(self.file)
            if self.keep is None:
                yield from block
            else:
                for row in block:
                    yield [row[i] for i in self.keep]

    def __getitem__(self, item):
        if isinstance(item, slice):
            start, stop, step = item.indices(len(self))
            if step < 0:
                return list(self)[item]
            return list(islice(self, start, stop, step))
        if item < 0:
            item += len(self)
        if not 0 <= item < len(self):
            raise IndexError(item)
        return next(islice(self, item, None))

    def __del__(self):
        if getattr(self, "file", None) is not None:
            self.file.close()
