# -*- coding: utf-8 -*-
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QLineEdit, QCheckBox, QScrollArea, QWidget)
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QCursor
import pandas as pd


class ColumnFilterPopup(QDialog):
    def __init__(self, parent, col_name, unique_values, active_filter, on_apply, on_sort, x, y):
        # Using Qt.Popup window flag gives us borderless popups that auto-dismiss on focus loss
        super().__init__(parent, Qt.Popup)
        self.setObjectName("filter_popup")
        self.setStyleSheet("""
            QDialog#filter_popup {
                background-color: #1e2127;
                border: 1px solid #4b4f57;
            }
            QLabel {
                color: #4fc3f7;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton {
                background-color: #2d3139;
                color: white;
                font-size: 10px;
                border-radius: 3px;
                padding: 4px;
            }
            QPushButton:hover {
                background-color: #0288d1;
            }
            QLineEdit {
                background-color: #17191d;
                border: 1px solid #4b4f57;
                border-radius: 3px;
                color: #f0f0f0;
                padding: 4px;
            }
            QCheckBox {
                spacing: 6px;
                font-size: 10px;
            }
            QScrollArea {
                border: 1px solid #2d3139;
                background-color: #17191d;
            }
        """)

        # Dimensions
        self.resize(250, 360)
        self.move(x, y)

        self.col_name = col_name
        self.unique_values = sorted([str(v).strip() for v in unique_values if pd.notna(v)], key=str.lower)
        self.active_filter = active_filter
        self.on_apply = on_apply
        self.on_sort = on_sort

        # Default selection
        if self.active_filter is not None:
            self.selected_values = set(self.active_filter)
        else:
            self.selected_values = set(self.unique_values)

        self.checkbox_widgets = {}

        self.build_ui()
        self.setFocus()

    def build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        # 1. Title
        title = QLabel(f"Filter: {self.col_name.replace('_', ' ')}")
        layout.addWidget(title)

        # 2. Sort Section
        sort_layout = QHBoxLayout()
        sort_layout.setSpacing(5)

        btn_sort_asc = QPushButton("Sort A to Z ▲")
        btn_sort_asc.clicked.connect(self.sort_asc)
        sort_layout.addWidget(btn_sort_asc)

        btn_sort_desc = QPushButton("Sort Z to A ▼")
        btn_sort_desc.clicked.connect(self.sort_desc)
        sort_layout.addWidget(btn_sort_desc)

        layout.addLayout(sort_layout)

        # Separator line
        sep = QWidget()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background-color: #2d3139;")
        layout.addWidget(sep)

        # 3. Search Field
        self.search_entry = QLineEdit()
        self.search_entry.setPlaceholderText("Search values...")
        self.search_entry.textChanged.connect(self.filter_list)
        layout.addWidget(self.search_entry)

        # 4. Selection Buttons
        select_layout = QHBoxLayout()
        select_layout.setSpacing(5)

        btn_all = QPushButton("Select All")
        btn_all.setStyleSheet("background-color: #2ca0df;")
        btn_all.clicked.connect(self.select_all)
        select_layout.addWidget(btn_all)

        btn_none = QPushButton("Clear All")
        btn_none.setStyleSheet("background-color: #4b4f57;")
        btn_none.clicked.connect(self.clear_all)
        select_layout.addWidget(btn_none)

        layout.addLayout(select_layout)

        # 5. Scroll Area
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(150)

        self.scroll_content = QWidget()
        self.scroll_content.setStyleSheet("background-color: #17191d;")
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(4, 4, 4, 4)
        self.scroll_layout.setSpacing(4)
        self.scroll_layout.addStretch()  # Stretch at bottom

        self.populate_checkboxes()

        self.scroll.setWidget(self.scroll_content)
        layout.addWidget(self.scroll)

        # 6. Action buttons (Apply / Cancel)
        action_layout = QHBoxLayout()
        action_layout.setSpacing(5)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.setStyleSheet("background-color: #4b4f57; font-weight: normal;")
        btn_cancel.clicked.connect(self.reject)
        action_layout.addWidget(btn_cancel)

        btn_apply = QPushButton("Apply")
        btn_apply.setStyleSheet("background-color: #2ca0df; font-weight: bold;")
        btn_apply.clicked.connect(self.apply_filter)
        action_layout.addWidget(btn_apply)

        layout.addLayout(action_layout)

    def populate_checkboxes(self):
        # Insert check boxes before the bottom stretch
        for val in self.unique_values:
            is_checked = val in self.selected_values
            cb = QCheckBox(val)
            cb.setChecked(is_checked)
            cb.stateChanged.connect(lambda state, v=val: self.on_checkbox_toggle(v, state))
            # Insert at the second-to-last index (before the stretch)
            self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, cb)
            self.checkbox_widgets[val] = cb

    def on_checkbox_toggle(self, val, state):
        if state == Qt.Checked.value or state == True:
            self.selected_values.add(val)
        else:
            self.selected_values.discard(val)

    def select_all(self):
        search_text = self.search_entry.text().lower()
        for val, cb in self.checkbox_widgets.items():
            if search_text and search_text not in val.lower():
                continue
            cb.setChecked(True)
            self.selected_values.add(val)

    def clear_all(self):
        search_text = self.search_entry.text().lower()
        for val, cb in self.checkbox_widgets.items():
            if search_text and search_text not in val.lower():
                continue
            cb.setChecked(False)
            self.selected_values.discard(val)

    def filter_list(self, text):
        search_text = text.lower()
        for val, cb in self.checkbox_widgets.items():
            if not search_text:
                cb.show()
            elif search_text in val.lower():
                cb.show()
            else:
                cb.hide()

    def sort_asc(self):
        self.on_sort(True)
        self.accept()

    def sort_desc(self):
        self.on_sort(False)
        self.accept()

    def apply_filter(self):
        self.on_apply(self.selected_values)
        self.accept()


class SheetFilterManager:
    def __init__(self, table_view, original_df, populate_func):
        self.table_view = table_view
        self.original_df = original_df
        self.populate_func = populate_func
        self.active_filters = {}  # col -> set of allowed values
        self.sort_col = None
        self.sort_desc = False

        self.setup_headings()

    def update_data(self, new_df):
        self.original_df = new_df
        self.active_filters.clear()
        self.sort_col = None
        self.sort_desc = False
        self.setup_headings()

    def setup_headings(self):
        # Connect to section clicked of QTableView horizontalHeader
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            try:
                self.table_view.horizontalHeader().sectionClicked.disconnect()
            except Exception:
                pass
        self.table_view.horizontalHeader().sectionClicked.connect(self.on_column_select)

    def on_column_select(self, col_idx):
        if self.original_df is None or self.original_df.empty:
            return

        model = self.table_view.model()
        if not model:
            return

        # Fetch clean header text
        col_name = str(model.headerData(col_idx, Qt.Horizontal, Qt.DisplayRole))
        clean_col_name = col_name
        for indicator in ["  ▲", "  ▼", "  [🔍]"]:
            clean_col_name = clean_col_name.replace(indicator, "")

        # Find match in DataFrame
        col_in_df = None
        for c in self.original_df.columns:
            if c == clean_col_name or c.replace("_", " ") == clean_col_name.replace("_", " "):
                col_in_df = c
                break

        if col_in_df is None:
            return

        # Show filter popup relative to the header section position
        header = self.table_view.horizontalHeader()
        section_pos = header.sectionPosition(col_idx)
        header_height = header.height()

        # Map local section coords to screen coordinate
        local_point = QPoint(section_pos, header_height)
        global_point = self.table_view.mapToGlobal(local_point)

        # Show popup at the computed location
        self.show_popup(col_in_df, global_point.x(), global_point.y())

    def show_popup(self, col, x, y):
        if self.original_df is None or self.original_df.empty:
            return

        unique_vals = self.original_df[col].dropna().astype(str).str.strip().unique()
        active_f = self.active_filters.get(col, None)

        # Retrieve ColumnFilterPopup class dynamically to bypass Python 3.11+ interpreter name caching issues in signal contexts
        cls = globals()['ColumnFilterPopup']
        popup = cls(
            parent=self.table_view.window(),
            col_name=col,
            unique_values=unique_vals,
            active_filter=active_f,
            on_apply=lambda vals: self.apply_filter(col, vals),
            on_sort=lambda asc: self.apply_sort(col, asc),
            x=x, y=y
        )
        popup.exec()

    def apply_filter(self, col, selected_vals):
        unique_vals = set(self.original_df[col].dropna().astype(str).str.strip().unique())

        if len(selected_vals) == len(unique_vals) or len(selected_vals) == 0:
            self.active_filters.pop(col, None)
        else:
            self.active_filters[col] = selected_vals

        self.filter_and_refresh()

    def apply_sort(self, col, ascending):
        self.sort_col = col
        self.sort_desc = not ascending
        self.filter_and_refresh()

    def get_filtered_df(self):
        if self.original_df is None or self.original_df.empty:
            return pd.DataFrame()

        df = self.original_df.copy()

        for col, allowed_vals in self.active_filters.items():
            df = df[df[col].astype(str).str.strip().isin(allowed_vals)]

        if self.sort_col:
            try:
                df = df.sort_values(
                    by=self.sort_col,
                    ascending=not self.sort_desc,
                    key=lambda s: pd.to_numeric(s, errors='ignore')
                )
            except Exception:
                df = df.sort_values(by=self.sort_col, ascending=not self.sort_desc)

        return df

    def filter_and_refresh(self):
        filtered_df = self.get_filtered_df()
        self.populate_func(filtered_df)
        self.update_headings_visuals()

    def update_headings_visuals(self):
        # Note: Horizontal header labels are managed by the Model's headerData.
        # We notify the model to update its headers based on sort/filter state.
        model = self.table_view.model()
        if hasattr(model, "update_header_indicators"):
            model.update_header_indicators(self.sort_col, self.sort_desc, self.active_filters)
            # Trigger header redraw
            self.table_view.horizontalHeader().headerDataChanged(Qt.Horizontal, 0, model.columnCount() - 1)
