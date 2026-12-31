"""无序返回的大批次按 SQL 输入序号分组，避免要求服务器再全量排序。"""

from collections import defaultdict
from tempfile import TemporaryFile
import pickle

GROUP_CELLS = 400_000


class MatchGroups:
    """仅供当前查询线程使用，私有临时文件从不打开外来路径。"""

    def __init__(self, keys, fields):
        self.keys = keys
        self.cols = ["_lookup_ordinal", *fields]
        self.memory = defaultdict(list)
        self.offsets = defaultdict(list)
        self.count = 0
        self.file = None

    def __len__(self):
        return self.count

    def add(self, cols, batch):
        if cols != self.cols:
            raise ValueError("匹配结果列与请求不一致，已中止以免错列")
        for raw in batch:
            if len(raw) != len(cols):
                raise ValueError("返回行宽与列定义不一致")
            ordinal = raw[0]
            if type(ordinal) is not int or not 0 <= ordinal < len(self.keys):
                raise ValueError("数据库查询序号异常")
            self.memory[self.keys[ordinal]].append(tuple(raw))
        self.count += len(batch)
        if self.file is not None or self.count * len(cols) > GROUP_CELLS:
            if self.file is None:
                self.file = TemporaryFile(mode="w+b")
            for key, rows in self.memory.items():
                self.offsets[key].append(self.file.tell())
                pickle.dump(rows, self.file, protocol=5)
            self.memory.clear()

    def records(self, key):
        if self.file is None:
            return self.memory.pop(key, ())
        if key not in self.offsets:
            return ()
        return self._disk_rows(key)

    def _disk_rows(self, key):
        for offset in self.offsets.pop(key, ()):
            self.file.seek(offset)
            yield from pickle.load(self.file)

    def close(self):
        if self.file is not None:
            self.file.close()
