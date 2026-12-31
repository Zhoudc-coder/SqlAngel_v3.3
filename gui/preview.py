"""只读预览。由视图按可见单元格请求显示值。"""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtWidgets import QTableView, QTableWidgetItem


class PreviewModel(QAbstractTableModel):
    headers = ()
    rows = ()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            return str(self.headers[section]) if orientation == Qt.Horizontal else str(section + 1)

    def data(self, index, role=Qt.DisplayRole):
        if role in (Qt.DisplayRole, Qt.ToolTipRole) and index.isValid():
            value = self.rows[index.row()][index.column()]
            return "" if value is None else str(value)


class Preview(QTableView):
    def __init__(self):
        super().__init__()
        self.setModel(PreviewModel(self))

    def reset_data(self, headers, rows):
        model = self.model()
        model.beginResetModel()
        model.headers, model.rows = headers, rows
        model.endResetModel()

    def clear(self):
        self.reset_data([], [])

    def rowCount(self):
        return self.model().rowCount()

    def item(self, row, column):
        index = self.model().index(row, column)
        return QTableWidgetItem(index.data()) if index.isValid() else None
