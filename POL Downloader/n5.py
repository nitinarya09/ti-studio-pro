import sys
import os
import threading
import queue
import time
import re
import calendar
import shutil
from datetime import datetime
import pandas as pd
from playwright.sync_api import sync_playwright

try:
    from desktop_helper import get_real_desktop
except Exception:
    def get_real_desktop():
        return os.path.join(os.path.expanduser("~"), "Desktop")

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QLineEdit, QPushButton,
    QTextEdit, QProgressBar, QComboBox, QCheckBox, QScrollArea, QDialog,
    QVBoxLayout, QHBoxLayout, QGridLayout, QSizePolicy, QCalendarWidget
)
from PySide6.QtCore import Qt, QObject, Signal, Slot, QTimer
from PySide6.QtGui import QFont, QPalette, QColor, QTextCharFormat, QTextCursor, QPainter, QBrush, QPixmap, QIcon

# --- GLOBAL AESTHETIC STYLING ---
QSS_STYLESHEET = """
QWidget {
    background-color: #0F1015;
    color: #E3E5E8;
    font-family: 'Segoe UI', Arial, sans-serif;
    font-size: 13px;
}

QFrame {
    border: none;
}

QFrame#login_frame, QFrame#param_frame, QFrame#major_frame, QFrame#dashboard_frame, QFrame#header_card, QFrame#ddo_frame, QFrame#log_frame {
    background-color: #171821;
    border: 1px solid #2C2F3C;
    border-radius: 8px;
}

QLabel {
    background-color: transparent;
    color: #E3E5E8;
}

QLabel#lbl_section_title {
    color: #007ACC;
    font-size: 14px;
    font-weight: bold;
}

QLineEdit, QComboBox {
    background-color: #0F1015;
    border: 1px solid #2C2F3C;
    border-radius: 6px;
    padding: 6px 10px;
    color: #E3E5E8;
}

QLineEdit:focus, QComboBox:focus {
    border: 1px solid #007ACC;
    background-color: #12131A;
}

QLineEdit:disabled, QComboBox:disabled {
    background-color: #16171F;
    border: 1px solid #22242F;
    color: #626575;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 25px;
    border-left: none;
}

QComboBox QAbstractItemView {
    background-color: #171821;
    border: 1px solid #2C2F3C;
    selection-background-color: #007ACC;
    selection-color: white;
}

QPushButton {
    background-color: #2E303B;
    color: #E3E5E8;
    border: 1px solid #3F4252;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: bold;
    min-height: 28px;
}

QPushButton:hover {
    background-color: #3F4252;
    border: 1px solid #4F5368;
}

QPushButton:pressed {
    background-color: #23242D;
}

QPushButton:disabled {
    background-color: #16171F;
    border: 1px solid #22242F;
    color: #626575;
}

QPushButton#btn_run {
    background-color: #007ACC;
    border: 1px solid #008AE6;
    color: white;
}

QPushButton#btn_run:hover {
    background-color: #0090FF;
    border: 1px solid #1AA0FF;
}

QPushButton#btn_run:pressed {
    background-color: #0060A3;
}

QPushButton#btn_retry {
    background-color: #C0392B;
    border: 1px solid #D94D3C;
    color: white;
}

QPushButton#btn_retry:hover {
    background-color: #E74C3C;
    border: 1px solid #EC6453;
}

QPushButton#btn_retry:pressed {
    background-color: #962D22;
}

QPushButton#btn_stop {
    background-color: #D35400;
    border: 1px solid #E67E22;
    color: white;
}

QPushButton#btn_stop:hover {
    background-color: #E67E22;
    border: 1px solid #F39C12;
}

QPushButton#btn_stop:pressed {
    background-color: #A04000;
}

QPushButton#btn_fetch_ddo {
    background-color: #E67E22;
    border: 1px solid #F39C12;
    color: white;
}

QPushButton#btn_fetch_ddo:hover {
    background-color: #D35400;
    border: 1px solid #E67E22;
}

QPushButton#btn_fetch_ddo:pressed {
    background-color: #A04000;
}

QPushButton#btn_fetch_local_ddo {
    background-color: #2E86C1;
    border: 1px solid #3498DB;
    color: white;
}

QPushButton#btn_fetch_local_ddo:hover {
    background-color: #2471A3;
    border: 1px solid #2E86C1;
}

QPushButton#btn_fetch_local_ddo:pressed {
    background-color: #1A5276;
}



QListWidget {
    background-color: #0F1015;
    border: 1px solid #2C2F3C;
    border-radius: 6px;
    padding: 4px;
}

QListWidget::item {
    background-color: transparent;
    padding: 6px 8px;
    border-radius: 4px;
    margin-bottom: 2px;
    color: #E3E5E8;
}

QListWidget::item:hover {
    background-color: #1C1D26;
    color: white;
}

QListWidget::item:selected {
    background-color: #262936;
    color: #60CDFF;
}

QTextEdit#status_box {
    background-color: #07080A;
    border: 1px solid #1C1D24;
    border-radius: 6px;
    color: #FFC107;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12px;
    padding: 8px;
}

QProgressBar {
    background-color: #171821;
    border: 1px solid #2C2F3C;
    border-radius: 6px;
    text-align: center;
    color: white;
    font-weight: bold;
}

QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #007ACC, stop:1 #00D2FF);
    border-radius: 5px;
}
"""

def restore_browser_window_if_minimized(gui_self):
    # Keep browser minimized if the flag is active
    if getattr(gui_self, 'keep_browser_minimized_flag', False):
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            
            # Keep GUI on screen
            gui_self.raise_()
            gui_self.activateWindow()
            
            def enum_windows_callback(hwnd, lParam):
                if user32.IsWindowVisible(hwnd):
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buff = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buff, length + 1)
                        title = buff.value
                        if "IFMS_Automation_Browser_Instance" in title:
                            if not user32.IsIconic(hwnd):
                                user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE = 6
                                gui_self.after(50, lambda: [gui_self.raise_(), gui_self.activateWindow()])
                            return False
                return True
                
            user32.EnumWindows(WNDENUMPROC(enum_windows_callback), 0)
        except Exception:
            pass
        return

    # Do not forcefully restore if the user manually hid the browser
    if getattr(gui_self, 'browser_hidden_by_user', False):
        return
        
    try:
        import ctypes
        from ctypes import wintypes
        
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        
        def enum_windows_callback(hwnd, lParam):
            if user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buff, length + 1)
                    title = buff.value
                    if "IFMS_Automation_Browser_Instance" in title:
                        if user32.IsIconic(hwnd):
                            user32.ShowWindow(hwnd, 9)  # SW_RESTORE = 9
                            # Push browser to bottom of Z-order
                            user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)
                            gui_self.after(50, lambda: [gui_self.raise_(), gui_self.activateWindow()])
                        return False  
            return True
            
        user32.EnumWindows(WNDENUMPROC(enum_windows_callback), 0)
    except Exception as e:
        pass

def split_date_range_by_months(from_date_str, to_date_str):
    from datetime import datetime
    try:
        start_date = datetime.strptime(from_date_str, "%d/%m/%y" if len(from_date_str.split('/')[-1]) == 2 else "%d/%m/%Y")
        end_date = datetime.strptime(to_date_str, "%d/%m/%y" if len(to_date_str.split('/')[-1]) == 2 else "%d/%m/%Y")
    except Exception as e:
        return [(from_date_str, to_date_str)]
    
    segments = []
    curr = start_date
    while curr <= end_date:
        year = curr.year
        month = curr.month
        
        if curr == start_date:
            seg_start = start_date
        else:
            seg_start = datetime(year, month, 1)
            
        last_day_of_month = calendar.monthrange(year, month)[1]
        month_end = datetime(year, month, last_day_of_month)
        
        if month_end > end_date:
            seg_end = end_date
        else:
            seg_end = month_end
            
        segments.append((seg_start.strftime("%d/%m/%Y"), seg_end.strftime("%d/%m/%Y")))
        
        if month == 12:
            curr = datetime(year + 1, 1, 1)
        else:
            curr = datetime(year, month + 1, 1)
            
    return segments

# =========================================================
# TREASURY DATA 
# =========================================================

TREASURY_IDS = {
    "010-BAL-BALAGHAT TREASURY": "18312~010~BALAGHAT TREASURY",
    "020-BAD-Barwani District Treasury": "18071~020~Barwani District Treasury",
    "030-BET-Betul District Treasury": "17863~030~Betul District Treasury",
    "040-BHI-Bhind Treasury": "17575~040~Bhind Treasury",
    "050-BPL-District Treasury Office Bhopal": "17472~050~District Treasury Office Bhopal",
    "051-VIN-Vindhyachal Treasury": "17465~051~Vindhyachal Treasury",
    "052-VAL-Vallabh Bhawan Treasury, Bhopal": "17470~052~Vallabh Bhawan Treasury, Bhopal",
    "054-CTB-Principal Treasury Officer Centre Treasury Bhopal": "50027814~054~Principal Treasury Officer Centre Treasury Bhopal",
    "060-CHA-Chhatarpur Treasury": "17081~060~Chhatarpur Treasury",
    "070-CHI-Chhindwara Treasury": "16858~070~Chhindwara Treasury",
    "080-DAM-Damoh Treasury": "16573~080~Damoh Treasury",
    "090-DAT-Datia Treasury": "16419~090~Datia Treasury",
    "100-DEW-Dewas Treasury": "16304~100~Dewas Treasury",
    "110-DHA-Dhar Treasury": "16117~110~Dhar Treasury",
    "120-DIN-Dindori Treasury": "15743~120~Dindori Treasury",
    "130-GUN-Guna Treasury": "15710~130~Guna Treasury",
    "140-GWL-Gwalior Gorkhi Treasury": "15549~140~Gwalior Gorkhi Treasury",
    "141-MML-Motimahal Gwalior Treasury": "15547~141~Motimahal Gwalior Treasury",
    "150-HAR-Harda Treasury": "15292~150~Harda Treasury",
    "160-HOS-Hoshangabad Treasury": "15182~160~Hoshangabad Treasury",
    "170-IND-Indore District Treasury": "14925~170~Indore District Treasury",
    "171-INC-Indore City Treasury": "14929~171~Indore City Treasury",
    "180-JBP-Jabalpur District Treasury": "14605~180~Jabalpur District Treasury",
    "181-JBP-Jabalpur City Treasury": "14593~181~Jabalpur City Treasury",
    "190-JHA-Jhabua Treasury": "14278~190~Jhabua Treasury",
    "200-KAT-Katni Treasury": "14080~200~Katni Treasury",
    "210-KHA-Khandva Treasury": "13880~210~Khandva Treasury",
    "220-KAR-Khargaun Treasury": "13688~220~Khargaun Treasury",
    "230-MAN-Mandla Treasury": "13412~230~Mandla Treasury",
    "240-MND-Mandsaur Treasury": "13136~240~Mandsaur Treasury",
    "250-MOE-Morena Treasury": "12959~250~Morena Treasury",
    "260-NAR-Narsinghpur Treasury": "12775~260~Narsinghpur Treasury",
    "270-NEE-Neemuch District Treasury": "12605~270~Neemuch District Treasury",
    "280-PAN-Panna Treasury": "12473~280~Panna Treasury",
    "290-RIS-Raisen Treasury": "12326~290~Raisen Treasury",
    "300-RAJ-Rajgarh Treasury": "12147~300~Rajgarh Treasury",
    "310-RAT-Ratlam Treasury": "11969~310~Ratlam Treasury",
    "320-REW-Rewa Treasury": "11741~320~Rewa Treasury",
    "330-SAG-Sagar Treasury": "11416~330~Sagar Treasury",
    "340-SAT-Satna Treasury": "11125~340~Satna Treasury",
    "350-SEH-Sehore Treasury": "10878~350~Sehore Treasury",
    "360-SEO-Seoni Treasury": "10703~360~Seoni Treasury",
    "370-SHA-Shahdol Treasury": "10460~370~Shahdol Treasury",
    "380-SAJ-Shajapur Treasury": "10266~380~Shajapur Treasury",
    "390-SHI-Shivpuri Treasury": "10120~390~Shivpuri Treasury",
    "400-SHE-Sheopur Treasury": "9963~400~Sheopur Treasury",
    "410-SID-Seedhi Treasury": "9855~410~Seedhi Treasury",
    "420-TIK-Tikamgarh Treasury": "9660~420~Tikamgarh Treasury",
    "430-UJJ-Ujjain Treasury": "9491~430~Ujjain Treasury",
    "440-UMA-Umaria Treasury": "9242~440~Umaria Treasury",
    "450-VID-Vidisha Treasury": "9123~450~Vidisha Treasury",
    "460-ANU-Anupur Treasury": "18665~460~Anupur Treasury",
    "470-ASH-Ashoknagar Treasury": "18483~470~Ashoknagar Treasury",
    "480-BUR-Burhanpur Treasury": "18393~480~Burhanpur Treasury",
    "490-ALI-Alirajpur Treasury": "8950~490~Alirajpur Treasury",
    "500-SNG-Singrauli Treasury": "8833~500~Singrauli Treasury",
    "510-AGR-Agar Malwa Treasury": "18736~510~Agar Malwa Treasury",
    "520-NIW-District Treasury Office Niwari": "50027813~520~District Treasury Office Niwari"
}



# =========================================================
# COMPATIBILITY LAYER CLASSES
# =========================================================

class CompatibleLineEdit(QLineEdit):
    def delete(self, start, end=None):
        self.clear()
        
    def insert(self, index, string):
        self.setText(string)
        
    def get(self):
        return self.text()

class CompatibleComboBox(QComboBox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setCursor(Qt.PointingHandCursor)

    def get(self):
        return self.currentText()

class CompatibleButton(QPushButton):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)

    def configure(self, **kwargs):
        if 'text' in kwargs:
            self.setText(kwargs['text'])
        if 'state' in kwargs:
            self.setEnabled(kwargs['state'] == 'normal')

class CompatibleLabel(QLabel):
    def configure(self, **kwargs):
        if 'text' in kwargs:
            self.setText(kwargs['text'])

class CompatibleProgressBar(QProgressBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 100)
        self.setValue(0)
        self.setTextVisible(False)
        
    def set(self, val):
        self.setValue(int(val * 100))

class CompatibleTextbox(QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        
    def insert(self, index, text, tag="normal"):
        color_map = {
            "success": "#2ECC71",
            "skipped": "#F1C40F",
            "failed": "#E74C3C",
            "normal": "#E0E0E0"
        }
        color = color_map.get(tag, "#E0E0E0")
        
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        cursor.setCharFormat(fmt)
        cursor.insertText(text)
        self.setTextCursor(cursor)
        
    def see(self, index):
        if index == "end":
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
            
    def tag_config(self, tag, foreground):
        pass

class CompatibleBooleanVar:
    def __init__(self, value=False):
        self._value = value
        self._checkbox = None
        
    def get(self):
        if self._checkbox:
            return self._checkbox.isChecked()
        return self._value
        
    def set(self, val):
        self._value = val
        if self._checkbox:
            self._checkbox.setChecked(val)

class CompatibleCheckBox(QCheckBox):
    def __init__(self, parent=None, text="", variable=None, command=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self._variable = variable
        if variable:
            variable._checkbox = self
            self.setChecked(variable._value)
            
        if command:
            self.stateChanged.connect(lambda state: command())
            
    def configure(self, **kwargs):
        if 'state' in kwargs:
            self.setEnabled(kwargs['state'] == 'normal')

class GuiInvoker(QObject):
    invoke_signal = Signal(object)
    
    def __init__(self):
        super().__init__()
        self.invoke_signal.connect(self.run_callable)
        
    @Slot(object)
    def run_callable(self, fn):
        try:
            fn()
        except Exception as e:
            pass

# =========================================================
# HOVER PROGRESS OVERLAY
# =========================================================

class FetchProgressOverlay(QWidget):
    def __init__(self, parent=None, cancel_callback=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        
        # Main layout
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        
        # Card container
        self.card = QFrame(self)
        self.card.setObjectName("OverlayCard")
        self.card.setFixedSize(450, 260)
        self.card.setStyleSheet("""
            #OverlayCard {
                background-color: #1E1E24;
                border: 2px solid #5DA9E9;
                border-radius: 12px;
            }
            QLabel {
                background-color: transparent;
                border: none;
            }
        """)
        
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(30, 25, 30, 25)
        card_layout.setSpacing(15)
        
        self.title_label = QLabel("Fetching DDO List", self.card)
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setStyleSheet("color: #5DA9E9; font-size: 20px; font-weight: bold;")
        card_layout.addWidget(self.title_label)
        
        self.status_label = QLabel("Initializing browser...", self.card)
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: white; font-size: 13px; font-weight: 500;")
        card_layout.addWidget(self.status_label)
        
        # Modern ProgressBar
        self.progress_bar = QProgressBar(self.card)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background-color: #2B2B30;
                border: none;
                border-radius: 6px;
                height: 12px;
            }
            QProgressBar::chunk {
                background-color: #5DA9E9;
                border-radius: 6px;
            }
        """)
        card_layout.addWidget(self.progress_bar)
        
        self.pct_label = QLabel("0%", self.card)
        self.pct_label.setAlignment(Qt.AlignCenter)
        self.pct_label.setStyleSheet("color: white; font-size: 15px; font-weight: bold;")
        card_layout.addWidget(self.pct_label)
        
        if cancel_callback:
            self.cancel_button = QPushButton("Cancel", self.card)
            self.cancel_button.setStyleSheet("""
                QPushButton {
                    background-color: #E74C3C;
                    color: white;
                    border: none;
                    border-radius: 4px;
                    font-size: 13px;
                    font-weight: bold;
                    height: 30px;
                }
                QPushButton:hover {
                    background-color: #C0392B;
                }
                QPushButton:pressed {
                    background-color: #962D22;
                }
            """)
            self.cancel_button.clicked.connect(cancel_callback)
            card_layout.addWidget(self.cancel_button)
            
        layout.addWidget(self.card)
        self.hide()
        
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QBrush(QColor(18, 18, 20, 215)))
        super().paintEvent(event)

# =========================================================
# CUSTOM MODALS
# =========================================================

class DatePickerModal(QDialog):
    def __init__(self, parent, target_entry):
        super().__init__(parent)
        self.setWindowTitle("Select Date")
        self.resize(320, 320)
        self.setModal(True)
        
        self.target_entry = target_entry
        
        layout = QVBoxLayout(self)
        
        self.cal = QCalendarWidget(self)
        self.cal.setGridVisible(True)
        self.cal.setStyleSheet("""
            QCalendarWidget QWidget { alternate-background-color: #252529; }
            QCalendarWidget QAbstractItemView:enabled {
                color: white;
                background-color: #34363A;
                selection-background-color: #3498DB;
                selection-color: white;
            }
        """)
        layout.addWidget(self.cal)
        
        self.btn = QPushButton("Confirm Date", self)
        self.btn.setStyleSheet("""
            QPushButton {
                background-color: #3498DB;
                color: white;
                font-weight: bold;
                padding: 6px;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #2980B9;
            }
        """)
        self.btn.clicked.connect(self.set_date)
        layout.addWidget(self.btn)

    def set_date(self):
        selected_date = self.cal.selectedDate()
        date_str = selected_date.toString("dd/MM/yyyy")
        self.target_entry.setText(date_str)
        self.accept()

class TreasuryPickerModal(QDialog):
    def __init__(self, parent, current_treasury, on_select_callback):
        super().__init__(parent)
        self.setWindowTitle("Select Treasury")
        self.resize(450, 550)
        self.setModal(True)

        self.on_select = on_select_callback
        self.buttons = []

        layout = QVBoxLayout(self)

        self.search_entry = QLineEdit(self)
        self.search_entry.setPlaceholderText("Search Treasury by Name or Code...")
        self.search_entry.textChanged.connect(self.filter_treasuries)
        self.search_entry.setStyleSheet("""
            QLineEdit {
                background-color: #121214;
                color: white;
                border: 1px solid #5DA9E9;
                border-radius: 4px;
                padding: 6px;
            }
        """)
        layout.addWidget(self.search_entry)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")

        self.scroll_widget = QWidget()
        self.scroll_widget.setObjectName("ScrollWidget")
        self.scroll_widget.setStyleSheet("#ScrollWidget { background-color: #1A1A1D; }")
        self.scroll_layout = QVBoxLayout(self.scroll_widget)
        self.scroll_layout.setAlignment(Qt.AlignTop)
        self.scroll_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll_layout.setSpacing(4)

        self.scroll_area.setWidget(self.scroll_widget)
        layout.addWidget(self.scroll_area)

        self.populate()

    def populate(self, filter_text=""):
        for btn in self.buttons:
            self.scroll_layout.removeWidget(btn)
            btn.deleteLater()
        self.buttons.clear()

        for t_name in sorted(TREASURY_IDS.keys()):
            if filter_text.lower() in t_name.lower():
                btn = QPushButton(t_name, self.scroll_widget)
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: transparent;
                        color: white;
                        text-align: left;
                        padding: 6px;
                        border: none;
                        font-size: 13px;
                    }
                    QPushButton:hover {
                        background-color: #3498DB;
                    }
                """)
                btn.clicked.connect(lambda checked=False, t=t_name: self.select(t))
                self.scroll_layout.addWidget(btn)
                self.buttons.append(btn)

    def filter_treasuries(self, text):
        self.populate(text)

    def select(self, t_name):
        self.on_select(t_name)
        self.accept()

# =========================================================
# MAIN GUI CLASS
# =========================================================

class ReportAutomationGUI(QMainWindow):

    def __init__(self):
        super().__init__()

        self.setWindowTitle("DEVELOPED BY AG(A&E)")
        self.browser_hidden_by_user = False
        self.keep_browser_minimized_flag = False
        self.is_dark_mode = True
        
        # --- GUI Thread Invoker ---
        self.invoker = GuiInvoker()
        
        # --- TRUE NATIVE WINDOWS MAXIMIZE ---
        try:
            from ctypes import windll
            windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        self.resize(1200, 800)
        
        def force_maximize():
            try:
                self.showMaximized()
            except Exception:
                pass
            
            try:
                import ctypes
                from ctypes import windll
                hwnd = windll.user32.GetParent(self.winId())
                if hwnd:
                    windll.user32.ShowWindow(hwnd, 3)
            except Exception:
                pass

        QTimer.singleShot(250, force_maximize)
        # -----------------------------------
        
        # --- THREADING AND STATE MANAGEMENT ---
        self.action_event = threading.Event()
        self.abort_event = threading.Event()
        self.download_stop_event = threading.Event()
        self.stats_lock = threading.Lock()
        self.current_action = None
        self.is_session_active = False
        
        self.download_params = {}
        self.failed_ddos_list = []
        self.pause_event = threading.Event()
        self.pause_event.set()
        self.global_ddo_cache = {}
        self.global_ddo_cache_lock = threading.Lock()
        self.needs_relogin = False
        self.relogin_lock = threading.Lock()
        self.relogin_succeeded = False
        self.session_generation = 0
        self.auto_retry_count = 0
        
        # Main Layout Setup
        # Find logo and window icon paths
        cag_logo_path = None
        icon_path = None
        base_paths = []
        if getattr(sys, 'frozen', False):
            base_paths = [
                getattr(sys, '_MEIPASS', ''),
                os.path.dirname(sys.executable)
            ]
        else:
            base_paths = [
                os.path.dirname(os.path.abspath(__file__))
            ]
        for bp in base_paths:
            if bp:
                test_path = os.path.join(bp, "cag logo.png")
                if os.path.exists(test_path):
                    cag_logo_path = test_path
                test_path_ico = os.path.join(bp, "logo.ico")
                if os.path.exists(test_path_ico):
                    icon_path = test_path_ico
                test_path_png = os.path.join(bp, "logo.png")
                if os.path.exists(test_path_png) and not icon_path:
                    icon_path = test_path_png

        if icon_path:
            self.setWindowIcon(QIcon(icon_path))

        # Set global dark stylesheet
        self.setStyleSheet(QSS_STYLESHEET)

        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(12)

        # 1. Header Card (Horizontal Card at the top)
        self.header_card = QFrame(central_widget)
        self.header_card.setObjectName("header_card")
        header_card_layout = QHBoxLayout(self.header_card)
        header_card_layout.setContentsMargins(12, 10, 12, 10)
        header_card_layout.setSpacing(15)

        # Logo Label (CAG Logo)
        logo_label = QLabel(self.header_card)
        logo_label.setFixedSize(64, 64)
        if cag_logo_path:
            pixmap = QPixmap(cag_logo_path)
            logo_label.setPixmap(pixmap.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            logo_label.setScaledContents(True)
        logo_label.setAlignment(Qt.AlignCenter)
        header_card_layout.addWidget(logo_label)

        # Header Text
        header_text_widget = QWidget(self.header_card)
        header_text_layout = QVBoxLayout(header_text_widget)
        header_text_layout.setContentsMargins(0, 0, 0, 0)
        header_text_layout.setSpacing(2)

        title_lbl = QLabel("POL Downloader", self.header_card)
        title_lbl.setFont(QFont("Segoe UI", 12, QFont.Bold))
        title_lbl.setStyleSheet("color: #60CDFF; background: transparent; border: none;")

        dept_lbl = QLabel("Indian Audit & Accounts Department", self.header_card)
        dept_lbl.setFont(QFont("Segoe UI", 9, QFont.Bold))
        dept_lbl.setStyleSheet("color: #FFFFFF; background: transparent; border: none;")

        sub_layout = QHBoxLayout()
        sub_layout.setContentsMargins(0, 0, 0, 0)
        sub_layout.setSpacing(10)

        dev_lbl = QLabel("Developed by AG(A&E)", self.header_card)
        dev_lbl.setFont(QFont("Segoe UI", 8))
        dev_lbl.setStyleSheet("color: #A3A6B4; background: transparent; border: none;")

        version_lbl = QLabel("Version 2.1", self.header_card)
        version_lbl.setFont(QFont("Segoe UI", 8, QFont.Bold))
        version_lbl.setStyleSheet("color: #007ACC; background: transparent; border: none;")

        sub_layout.addWidget(dev_lbl)
        sub_layout.addWidget(version_lbl)
        sub_layout.addStretch()

        header_text_layout.addWidget(title_lbl)
        header_text_layout.addWidget(dept_lbl)
        header_text_layout.addLayout(sub_layout)
        header_card_layout.addWidget(header_text_widget, stretch=1)

        main_layout.addWidget(self.header_card)

        # 2. Body Layout (Horizontal Layout)
        body_layout = QHBoxLayout()
        body_layout.setSpacing(12)
        main_layout.addLayout(body_layout)

        # =========================================================
        # LEFT COLUMN: SIDEBAR CONFIG
        # =========================================================
        self.sidebar_widget = QWidget(central_widget)
        sidebar_layout = QVBoxLayout(self.sidebar_widget)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(12)
        self.sidebar_widget.setFixedWidth(380)

        # --- LOGIN & CREDENTIALS CARD ---
        self.login_frame = QFrame(self.sidebar_widget)
        self.login_frame.setObjectName("login_frame")
        login_layout = QVBoxLayout(self.login_frame)
        login_layout.setContentsMargins(15, 12, 15, 12)
        login_layout.setSpacing(8)

        login_title = QLabel("Login Credentials", self.login_frame)
        login_title.setFont(QFont("Segoe UI", 10, QFont.Bold))
        login_title.setStyleSheet("color: #60CDFF; border: none;")
        login_layout.addWidget(login_title)

        login_grid = QGridLayout()
        login_grid.setContentsMargins(0, 0, 0, 0)
        login_grid.setSpacing(8)

        lbl_u = QLabel("Username:", self.login_frame)
        login_grid.addWidget(lbl_u, 0, 0)
        self.entry_user = CompatibleLineEdit(self.login_frame)
        login_grid.addWidget(self.entry_user, 0, 1)

        lbl_p = QLabel("Password:", self.login_frame)
        login_grid.addWidget(lbl_p, 1, 0)
        self.entry_pwd = CompatibleLineEdit(self.login_frame)
        self.entry_pwd.setEchoMode(QLineEdit.Password)
        login_grid.addWidget(self.entry_pwd, 1, 1)

        lbl_t = QLabel("Treasury:", self.login_frame)
        login_grid.addWidget(lbl_t, 2, 0)
        self.current_treasury = sorted(list(TREASURY_IDS.keys()))[0]
        self.btn_treasury = CompatibleButton(self.current_treasury, self.login_frame)
        self.btn_treasury.clicked.connect(self.open_treasury_picker)
        login_grid.addWidget(self.btn_treasury, 2, 1)
        login_layout.addLayout(login_grid)

        # Button row for Fetch DDO and Fetch Local DDO
        btn_row_layout = QHBoxLayout()
        btn_row_layout.setContentsMargins(0, 4, 0, 0)
        btn_row_layout.setSpacing(10)

        self.btn_fetch_ddo = CompatibleButton("Fetch DDO from IFMIS", self.login_frame)
        self.btn_fetch_ddo.setObjectName("btn_fetch_ddo")
        self.btn_fetch_ddo.setFont(QFont("Segoe UI", 9, QFont.Bold))
        self.btn_fetch_ddo.clicked.connect(self.trigger_fetch_phase)
        btn_row_layout.addWidget(self.btn_fetch_ddo, 6)

        self.btn_fetch_local_ddo = CompatibleButton("Fetch Local DDO", self.login_frame)
        self.btn_fetch_local_ddo.setObjectName("btn_fetch_local_ddo")
        self.btn_fetch_local_ddo.setFont(QFont("Segoe UI", 9, QFont.Bold))
        self.btn_fetch_local_ddo.clicked.connect(self.fetch_local_ddo)
        btn_row_layout.addWidget(self.btn_fetch_local_ddo, 4)
        login_layout.addLayout(btn_row_layout)
        sidebar_layout.addWidget(self.login_frame)

        # --- PARAMETERS CARD ---
        self.param_frame = QFrame(self.sidebar_widget)
        self.param_frame.setObjectName("param_frame")
        param_layout = QVBoxLayout(self.param_frame)
        param_layout.setContentsMargins(15, 12, 15, 12)
        param_layout.setSpacing(8)

        param_title = QLabel("Download Parameters", self.param_frame)
        param_title.setFont(QFont("Segoe UI", 10, QFont.Bold))
        param_title.setStyleSheet("color: #60CDFF; border: none;")
        param_layout.addWidget(param_title)

        param_grid = QGridLayout()
        param_grid.setContentsMargins(0, 0, 0, 0)
        param_grid.setSpacing(8)

        # From Date
        lbl_f = QLabel("From Date:", self.param_frame)
        param_grid.addWidget(lbl_f, 0, 0)
        from_row = QHBoxLayout()
        self.entry_from = CompatibleLineEdit(self.param_frame)
        self.entry_from.setPlaceholderText("DD/MM/YYYY")
        self.entry_from.setEnabled(False)
        self.btn_date_from = CompatibleButton("...", self.param_frame)
        self.btn_date_from.setEnabled(False)
        self.btn_date_from.clicked.connect(lambda: DatePickerModal(self, self.entry_from).exec())
        from_row.addWidget(self.entry_from, stretch=1)
        from_row.addWidget(self.btn_date_from)
        param_grid.addLayout(from_row, 0, 1)

        # To Date
        lbl_to_d = QLabel("To Date:", self.param_frame)
        param_grid.addWidget(lbl_to_d, 1, 0)
        to_row = QHBoxLayout()
        self.entry_to = CompatibleLineEdit(self.param_frame)
        self.entry_to.setPlaceholderText("DD/MM/YYYY")
        self.entry_to.setEnabled(False)
        self.btn_date_to = CompatibleButton("...", self.param_frame)
        self.btn_date_to.setEnabled(False)
        self.btn_date_to.clicked.connect(lambda: DatePickerModal(self, self.entry_to).exec())
        to_row.addWidget(self.entry_to, stretch=1)
        to_row.addWidget(self.btn_date_to)
        param_grid.addLayout(to_row, 1, 1)

        # Type (SNA/Non-SNA)
        lbl_ty = QLabel("Type:", self.param_frame)
        param_grid.addWidget(lbl_ty, 2, 0)
        self.sna_dropdown = CompatibleComboBox(self.param_frame)
        self.sna_dropdown.addItems(["Non-SNA", "SNA"])
        self.sna_dropdown.setEnabled(False)
        param_grid.addWidget(self.sna_dropdown, 2, 1)

        # Speed (Threads)
        lbl_threads = QLabel("Speed (Threads):", self.param_frame)
        param_grid.addWidget(lbl_threads, 3, 0)
        self.threads_dropdown = CompatibleComboBox(self.param_frame)
        self.threads_dropdown.addItems(["1", "2", "3"])
        self.threads_dropdown.setCurrentText("2")
        self.threads_dropdown.setEnabled(False)
        param_grid.addWidget(self.threads_dropdown, 3, 1)

        param_layout.addLayout(param_grid)
        sidebar_layout.addWidget(self.param_frame)
        
        
        sidebar_layout.addStretch()
        body_layout.addWidget(self.sidebar_widget)

        # =========================================================
        # RIGHT COLUMN: WORKSPACE
        # =========================================================
        self.right_frame = QWidget(central_widget)
        workspace_layout = QVBoxLayout(self.right_frame)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(12)

        # --- DASHBOARD CARD (STATS & PROGRESS) ---
        self.dashboard_frame = QFrame(self.right_frame)
        self.dashboard_frame.setObjectName("dashboard_frame")
        dashboard_layout = QHBoxLayout(self.dashboard_frame)
        dashboard_layout.setContentsMargins(15, 12, 15, 12)
        dashboard_layout.setSpacing(15)

        # Left: Stats Counters
        self.stats_frame = QFrame(self.dashboard_frame)
        stats_layout = QHBoxLayout(self.stats_frame)
        stats_layout.setContentsMargins(0, 0, 0, 0)
        stats_layout.setSpacing(15)

        self.lbl_downloaded = CompatibleLabel(self.stats_frame)
        self.lbl_downloaded.setText("Downloaded: 0")
        self.lbl_downloaded.setStyleSheet("color: #2ECC71; font-weight: bold; font-size: 14px; background: transparent;")
        stats_layout.addWidget(self.lbl_downloaded)

        self.lbl_skipped = CompatibleLabel(self.stats_frame)
        self.lbl_skipped.setText("Skipped: 0")
        self.lbl_skipped.setStyleSheet("color: #F1C40F; font-weight: bold; font-size: 14px; background: transparent;")
        stats_layout.addWidget(self.lbl_skipped)

        self.lbl_failed = CompatibleLabel(self.stats_frame)
        self.lbl_failed.setText("Failed: 0")
        self.lbl_failed.setStyleSheet("color: #E74C3C; font-weight: bold; font-size: 14px; background: transparent;")
        stats_layout.addWidget(self.lbl_failed)
        dashboard_layout.addWidget(self.stats_frame)

        dashboard_layout.addSpacing(20)

        # Right: Progress Bar
        self.progress_frame = QFrame(self.dashboard_frame)
        progress_layout = QHBoxLayout(self.progress_frame)
        progress_layout.setContentsMargins(0, 0, 0, 0)
        progress_layout.setSpacing(8)

        self.progress_bar = CompatibleProgressBar(self.progress_frame)
        progress_layout.addWidget(self.progress_bar)

        self.pct_label = CompatibleLabel(self.progress_frame)
        self.pct_label.setText("0%")
        self.pct_label.setStyleSheet("color: white; font-weight: bold; font-size: 14px; background: transparent;")
        progress_layout.addWidget(self.pct_label)
        dashboard_layout.addWidget(self.progress_frame, stretch=1)

        workspace_layout.addWidget(self.dashboard_frame)

        # --- BOTTOM WORKSPACE (CHECKLIST + EXECUTION & LOGS) ---
        bottom_split = QHBoxLayout()
        bottom_split.setSpacing(12)

        # --- DDO CHECKLIST CARD ---
        self.ddo_container = QFrame(self.right_frame)
        self.ddo_container.setObjectName("ddo_frame")
        ddo_layout = QVBoxLayout(self.ddo_container)
        ddo_layout.setContentsMargins(15, 12, 15, 12)
        ddo_layout.setSpacing(8)

        self.lbl_ddo_title = QLabel("Checklist DDOs", self.ddo_container)
        self.lbl_ddo_title.setFont(QFont("Segoe UI", 10, QFont.Bold))
        self.lbl_ddo_title.setStyleSheet("color: #60CDFF; border: none;")
        ddo_layout.addWidget(self.lbl_ddo_title)

        self.search_frame = QFrame(self.ddo_container)
        self.search_frame.setObjectName("search_frame")
        search_layout = QHBoxLayout(self.search_frame)
        search_layout.setContentsMargins(5, 2, 5, 2)
        self.search_entry = CompatibleLineEdit(self.search_frame)
        self.search_entry.setPlaceholderText("Search Fetched DDOs...")
        self.search_entry.setStyleSheet("QLineEdit { background-color: transparent; border: none; color: white; padding: 4px; }")
        self.search_entry.textChanged.connect(self.filter_ddos)
        search_layout.addWidget(self.search_entry)
        ddo_layout.addWidget(self.search_frame)

        self.checklist_frame = QScrollArea(self.ddo_container)
        self.checklist_frame.setWidgetResizable(True)
        self.checklist_frame.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")

        self.checklist_widget = QWidget()
        self.checklist_widget.setObjectName("ChecklistWidget")
        self.checklist_widget.setStyleSheet("#ChecklistWidget { background-color: #0F1015; border: 1px solid #2C2F3C; border-radius: 6px; }")
        self.checklist_layout = QVBoxLayout(self.checklist_widget)
        self.checklist_layout.setAlignment(Qt.AlignTop)
        self.checklist_layout.setContentsMargins(8, 8, 8, 8)
        self.checklist_layout.setSpacing(4)

        self.select_all_frame = QWidget(self.checklist_widget)
        self.select_all_frame.setStyleSheet("background-color: transparent; border: none;")
        self.select_all_layout = QHBoxLayout(self.select_all_frame)
        self.select_all_layout.setContentsMargins(0, 0, 0, 5)

        self.select_all_var = CompatibleBooleanVar(value=False)
        self.select_all_cb = CompatibleCheckBox(
            self.select_all_frame,
            text="SELECT ALL",
            variable=self.select_all_var,
            command=self.toggle_all_ddos
        )
        self.select_all_layout.addWidget(self.select_all_cb)

        self.lbl_selected_count = CompatibleLabel(self.select_all_frame)
        self.lbl_selected_count.setText("(0 selected)")
        self.lbl_selected_count.setStyleSheet("color: #60CDFF; font-weight: bold; margin-left: 10px; background: transparent;")
        self.select_all_layout.addWidget(self.lbl_selected_count)
        self.select_all_layout.addStretch()
        self.checklist_layout.addWidget(self.select_all_frame)

        self.ddo_checkboxes = {}
        self.ddo_widgets = {}
        self.live_ddos_list = []

        self.empty_state_lbl = CompatibleLabel(self.checklist_widget)
        self.empty_state_lbl.setText("Click 'Fetch DDO from IFMIS' to load list.")
        self.empty_state_lbl.setStyleSheet("color: #F1C40F; font-size: 13px; background: transparent;")
        self.checklist_layout.addWidget(self.empty_state_lbl, alignment=Qt.AlignCenter)

        self.checklist_frame.setWidget(self.checklist_widget)
        ddo_layout.addWidget(self.checklist_frame)
        bottom_split.addWidget(self.ddo_container, stretch=3)

        # --- EXECUTION & LOGS CARD ---
        self.left_frame = QFrame(self.right_frame)
        self.left_frame.setObjectName("log_frame")
        log_card_layout = QVBoxLayout(self.left_frame)
        log_card_layout.setContentsMargins(15, 12, 15, 12)
        log_card_layout.setSpacing(8)

        self.log_header = QLabel("Execution Log", self.left_frame)
        self.log_header.setFont(QFont("Segoe UI", 10, QFont.Bold))
        self.log_header.setStyleSheet("color: #60CDFF; border: none;")
        log_card_layout.addWidget(self.log_header)

        self.status_box = CompatibleTextbox(self.left_frame)
        self.status_box.setObjectName("status_box")
        log_card_layout.addWidget(self.status_box)

        # Action Buttons frame
        self.action_frame = QFrame(self.left_frame)
        action_layout = QHBoxLayout(self.action_frame)
        action_layout.setContentsMargins(0, 4, 0, 0)
        action_layout.setSpacing(8)

        self.btn_run = CompatibleButton("Waiting for DDO Fetch...", self.action_frame)
        self.btn_run.setObjectName("btn_run")
        self.btn_run.setEnabled(False)
        self.btn_run.setFixedHeight(36)
        self.btn_run.clicked.connect(self.trigger_download_phase)
        action_layout.addWidget(self.btn_run, stretch=3)

        self.btn_stop = CompatibleButton("Stop", self.action_frame)
        self.btn_stop.setObjectName("btn_stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.setFixedHeight(36)
        self.btn_stop.clicked.connect(self.trigger_stop_download)
        action_layout.addWidget(self.btn_stop, stretch=1)

        self.btn_retry = CompatibleButton("Retry Failed (0)", self.action_frame)
        self.btn_retry.setObjectName("btn_retry")
        self.btn_retry.setEnabled(False)
        self.btn_retry.setFixedHeight(36)
        self.btn_retry.clicked.connect(self.trigger_retry_phase)
        action_layout.addWidget(self.btn_retry, stretch=1)



        log_card_layout.addWidget(self.action_frame)
        bottom_split.addWidget(self.left_frame, stretch=4)

        workspace_layout.addLayout(bottom_split)
        body_layout.addWidget(self.right_frame, stretch=1)

        # Set cursor styles and pointing hand pointer for buttons/checkboxes
        self.setCursor(Qt.ArrowCursor)
        central_widget.setCursor(Qt.ArrowCursor)
        self.sidebar_widget.setCursor(Qt.ArrowCursor)
        self.right_frame.setCursor(Qt.ArrowCursor)
        self.login_frame.setCursor(Qt.ArrowCursor)
        self.param_frame.setCursor(Qt.ArrowCursor)
        self.dashboard_frame.setCursor(Qt.ArrowCursor)
        self.ddo_container.setCursor(Qt.ArrowCursor)
        self.checklist_frame.setCursor(Qt.ArrowCursor)
        self.checklist_widget.setCursor(Qt.ArrowCursor)
        self.left_frame.setCursor(Qt.ArrowCursor)
        self.action_frame.setCursor(Qt.ArrowCursor)
        for label in self.findChildren(QLabel):
            label.setCursor(Qt.ArrowCursor)
        # --- FETCH PROGRESS OVERLAY INITIALIZATION ---
        self.fetch_overlay = FetchProgressOverlay(central_widget, cancel_callback=self.cancel_fetch)
        self.fetch_overlay.setGeometry(self.rect())

        self.load_saved_credentials()

        # Set default cursors to arrow and ensure buttons/checkboxes have pointing hand cursors
        self.setCursor(Qt.ArrowCursor)
        central_widget.setCursor(Qt.ArrowCursor)
        self.left_frame.setCursor(Qt.ArrowCursor)
        self.right_frame.setCursor(Qt.ArrowCursor)
        self.ddo_container.setCursor(Qt.ArrowCursor)
        self.checklist_frame.setCursor(Qt.ArrowCursor)
        self.checklist_widget.setCursor(Qt.ArrowCursor)
        self.param_frame.setCursor(Qt.ArrowCursor)
        self.action_frame.setCursor(Qt.ArrowCursor)
        for label in self.findChildren(QLabel):
            label.setCursor(Qt.ArrowCursor)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'fetch_overlay') and self.fetch_overlay:
            self.fetch_overlay.setGeometry(self.rect())

    def after(self, ms, fn):
        if ms == 0:
            self.invoker.invoke_signal.emit(fn)
        else:
            self.invoker.invoke_signal.emit(lambda: QTimer.singleShot(ms, fn))

    def closeEvent(self, event):
        self.on_closing()
        event.accept()

    def maximize_browser_window(self):
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            
            def enum_windows_callback(hwnd, lParam):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buff, length + 1)
                    title = buff.value
                    if "IFMS_Automation_Browser_Instance" in title:
                        user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE = 3
                        user32.SetForegroundWindow(hwnd)
                        return False
                return True
                
            user32.EnumWindows(WNDENUMPROC(enum_windows_callback), 0)
        except Exception:
            pass

    def toggle_browser_visibility(self):
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        
        self.browser_hidden_by_user = not getattr(self, 'browser_hidden_by_user', False)
        
        def enum_windows_callback(hwnd, lParam):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buff, length + 1)
                title = buff.value
                if "IFMS_Automation_Browser_Instance" in title:
                    if self.browser_hidden_by_user:
                        user32.ShowWindow(hwnd, 0) # 0 = SW_HIDE
                    else:
                        user32.ShowWindow(hwnd, 9) # 9 = SW_RESTORE
                        user32.SetForegroundWindow(hwnd)
                    return False
            return True
            
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_windows_callback), 0)
        
        if self.browser_hidden_by_user:
            self.btn_toggle_browser.configure(text="Show Browser")
            self.log("Browser is now hidden in the background.")
        else:
            self.btn_toggle_browser.configure(text="Hide Browser")
            self.log("Browser is now visible.")

    def set_page_title(self, page):
        try:
            page.evaluate("if (!document.title.includes('IFMS_Automation_Browser_Instance')) { document.title = document.title + ' - IFMS_Automation_Browser_Instance'; }")
        except Exception:
            pass

    def start_browser_minimized_monitor(self):
        self.stop_browser_monitor = False
        self._check_browser_minimized()

    def _check_browser_minimized(self):
        if getattr(self, 'stop_browser_monitor', False) or self.abort_event.is_set():
            return
        restore_browser_window_if_minimized(self)
        self.after(1000, self._check_browser_minimized)

    def safe_logout_session(self, page=None):
        logout_urls = [
            "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=removeSessionIdFromMap",
            "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=logout",
            "https://ifmisprod.mptreasury.gov.in/IFMS/j_spring_security_logout",
        ]
        try:
            p = page or getattr(self, 'active_page', None)
            if p and not p.is_closed():
                try:
                    p.evaluate("""() => {
                        try { fetch('ifms.htm?actionFlag=removeSessionIdFromMap').catch(()=>{}); } catch(e){}
                        try { fetch('ifms.htm?actionFlag=logout').catch(()=>{}); } catch(e){}
                        try { fetch('j_spring_security_logout').catch(()=>{}); } catch(e){}
                    }""")
                except Exception:
                    pass
                for l_url in logout_urls:
                    try:
                        p.goto(l_url, timeout=5000, wait_until="domcontentloaded")
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            from services.voucher_session_manager import session_manager
            session_manager.safe_logout(silent=True)
        except Exception:
            pass

    def on_closing(self):
        self.abort_event.set()
        self.action_event.set() 
        self.safe_logout_session()
        if hasattr(self, 'active_browser') and self.active_browser:
            try:
                self.active_browser.close()
            except Exception:
                pass
            self.active_browser = None

    def log(self, message, tag="normal"):
        timestamp = time.strftime("%H:%M:%S")
        log_msg = f"[{timestamp}] {message}\n"
        if threading.current_thread() is threading.main_thread():
            self.status_box.insert("end", log_msg, tag)
            self.status_box.see("end")
        else:
            self.after(0, lambda: [self.status_box.insert("end", log_msg, tag), self.status_box.see("end")])

    def update_progress(self, value, text=None):
        if text is None:
            if value < 0.15:
                text = "Initializing automation engine..."
            elif value < 0.30:
                text = "Launching secure browser..."
            elif value < 0.45:
                text = "Navigating to portal..."
            elif value < 0.55:
                text = "Bypassing portal captcha..."
            elif value < 0.65:
                text = "Verifying authentication..."
            elif value < 0.70:
                text = "Navigating to reports page..."
            elif value < 0.96:
                text = "Loading DDO dropdown from treasury..."
            else:
                text = "Processing DDO list..."
                
        self.after(0, lambda: [
            self.fetch_overlay.progress_bar.setValue(int(value * 100)),
            self.fetch_overlay.pct_label.setText(f"{int(value * 100)}%"),
            self.fetch_overlay.status_label.setText(text)
        ])

    def find_treasury_key(self, try_cd):
        if not try_cd:
            return None
        try_cd_str = str(try_cd).strip().upper()
        clean_code = try_cd_str.lstrip("0")

        # Pass 1: Exact match on Short Code (parts[1]) or Numeric Code (parts[0])
        for key in TREASURY_IDS:
            parts = key.split("-")
            if len(parts) >= 2:
                if parts[1].strip().upper() == try_cd_str:
                    return key
                num_code = parts[0].strip().lstrip("0")
                if num_code == clean_code:
                    return key

        # Pass 2: Exact word match in full treasury name
        for key in TREASURY_IDS:
            parts = key.split("-")
            full_name = parts[-1].strip().upper()
            words = [w.strip() for w in re.split(r"\W+", full_name) if w.strip()]
            if try_cd_str in words:
                return key

        # Pass 3: Prefix match on treasury full name
        for key in TREASURY_IDS:
            parts = key.split("-")
            full_name = parts[-1].strip().upper()
            if full_name.startswith(try_cd_str):
                return key

        return None

    def pause_pol_download(self):
        if hasattr(self, 'pause_event'):
            self.pause_event.clear()
        self.log("⏸ Download paused by user.")

    def resume_pol_download(self):
        if hasattr(self, 'pause_event'):
            self.pause_event.set()
        self.log("▶ Resuming download...")

    def _resolve_ddo_file_path(self):
        base_path = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
        candidates = [
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "ddo.txt"),
            os.path.join(base_path, "ddo.txt"),
            os.path.join(base_path, "_internal", "POL Downloader", "ddo.txt"),
            os.path.join(base_path, "POL Downloader", "ddo.txt"),
        ]
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.insert(1, os.path.join(meipass, "POL Downloader", "ddo.txt"))
            candidates.insert(2, os.path.join(meipass, "ddo.txt"))
        try:
            from services.common import DOWNLOADER_DIR
            candidates.insert(0, os.path.join(DOWNLOADER_DIR, "ddo.txt"))
        except Exception:
            pass
        for cand in candidates:
            if cand and os.path.isfile(cand):
                return cand
        return os.path.join(base_path, "ddo.txt")

    def load_all_local_ddo_map(self):
        ddo_file_path = self._resolve_ddo_file_path()
        if not os.path.exists(ddo_file_path):
            return {}
        
        master_map = {}
        try:
            with open(ddo_file_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("==="):
                        continue
                    parts = line.split('-', 1)
                    code = parts[0].strip()
                    if code:
                        master_map[code] = line
        except Exception as e:
            self.log(f"Warning: Failed to read local ddo.txt index: {str(e)}")
        return master_map

    def load_ddos_from_local(self, treasury_key):
        parts = treasury_key.split('-')
        if not parts:
            return []
        code = parts[0].strip()
        
        ddo_file_path = self._resolve_ddo_file_path()
        if not os.path.exists(ddo_file_path):
            self.log(f"Warning: Local file ddo.txt not found at {ddo_file_path}", tag="failed")
            return []
            
        ddos = []
        in_target_section = False
        
        try:
            with open(ddo_file_path, "r", encoding="utf-8") as f:
                content = f.read()
        except UnicodeDecodeError:
            try:
                with open(ddo_file_path, "r", encoding="cp1252") as f:
                    content = f.read()
            except Exception as e:
                self.log(f"Error reading local ddo.txt: {str(e)}", tag="failed")
                return []
        except Exception as e:
            self.log(f"Error reading local ddo.txt: {str(e)}", tag="failed")
            return []
            
        for line in content.splitlines():
            line_str = line.strip()
            if not line_str:
                continue
            if line_str.startswith("==="):
                if line_str.replace(" ", "").startswith(f"==={code}-"):
                    in_target_section = True
                else:
                    in_target_section = False
            elif in_target_section:
                ddos.append(line_str)
        return ddos

    def fetch_local_ddo(self):
        self.log(f"Fetching DDOs locally for treasury: {self.current_treasury}...")
        local_ddos = self.load_ddos_from_local(self.current_treasury)
        if local_ddos:
            self.log(f"Successfully loaded {len(local_ddos)} DDOs from local ddo.txt.", tag="success")
            self._populate_ddos(local_ddos)
        else:
            self.log("Error: Local ddo.txt is empty or no section found for this treasury.", tag="failed")

    def open_treasury_picker(self):
        modal = TreasuryPickerModal(self, self.current_treasury, self.set_treasury)
        modal.exec()

    def set_treasury(self, treasury_name):
        self.current_treasury = treasury_name
        self.btn_treasury.configure(text=treasury_name)
        self.clear_ddo_list()
        self.log(f"Treasury changed to: {treasury_name}. Please Fetch DDO from IFMIS.")

    def clear_ddo_list(self):
        for ddo, cb in list(self.ddo_widgets.items()):
            self.checklist_layout.removeWidget(cb)
            cb.deleteLater()
        
        self.ddo_checkboxes.clear()
        self.ddo_widgets.clear()
        self.live_ddos_list.clear()
        self.select_all_var.set(False)
        self.update_selected_count()
        
        if not self.empty_state_lbl:
            self.empty_state_lbl = CompatibleLabel(self.checklist_widget)
            self.empty_state_lbl.setText("Click 'Fetch DDO from IFMIS' to load list.")
            self.empty_state_lbl.setStyleSheet("color: #F1C40F; font-size: 14px;")
            self.checklist_layout.addWidget(self.empty_state_lbl, alignment=Qt.AlignCenter)

    def filter_ddos(self, text=None):
        query = self.search_entry.get().lower()
        self.select_all_var.set(False)
        
        for ddo, cb in self.ddo_widgets.items():
            if query in ddo.lower():
                cb.setVisible(True)
            else:
                cb.setVisible(False)

    def toggle_all_ddos(self):
        state = self.select_all_var.get()
        query = self.search_entry.get().lower()
        
        for ddo, var in self.ddo_checkboxes.items():
            if query in ddo.lower():
                var.set(state)
        self.update_selected_count()

    def update_selected_count(self):
        selected_count = sum(1 for var in self.ddo_checkboxes.values() if var.get())
        if hasattr(self, 'lbl_selected_count'):
            self.lbl_selected_count.configure(text=f"({selected_count} selected)")

    def get_last_date(self, month, year):
        last = calendar.monthrange(year, month)[1]
        return f"{last:02d}/{month:02d}/{year}"

    def save_credentials(self):
        try:
            user = self.entry_user.get().strip()
            pwd = self.entry_pwd.get().strip()
            if not user:
                return
            allow_plaintext = False
            try:
                from services.common import load_runtime_settings, resolve_configured_storage_root, resolve_user_data_dir, _sanitize_folder_token
                cfg = load_runtime_settings()
                allow_plaintext = bool(cfg.get("allow_plaintext_credentials", False))
                configured_root = resolve_configured_storage_root(cfg)
                if configured_root:
                    target_dir = os.path.join(configured_root, _sanitize_folder_token(user, default="user", allow_hyphen=False))
                else:
                    target_dir = resolve_user_data_dir(user)
            except Exception:
                base_path = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
                target_dir = os.path.join(base_path, "USER_DATA", user)

            os.makedirs(target_dir, exist_ok=True)
            # Store encrypted DPAPI vault by default instead of plaintext credentials.txt
            try:
                from infrastructure.credential_vault import CredentialVault
                CredentialVault.save_vault(os.path.join(target_dir, "credential.vault"), {"username": user, "password": pwd})
            except Exception:
                pass
            if allow_plaintext:
                user_cred_path = os.path.join(target_dir, "credentials.txt")
                with open(user_cred_path, "w", encoding="utf-8") as f:
                    f.write(f"{user}\n{pwd}")
        except Exception as e:
            self.log(f"Warning: Error saving credentials: {str(e)}", tag="failed")

    def load_saved_credentials(self):
        try:
            base_path = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
            candidates = []
            vault_candidates = []
            try:
                from services.common import load_runtime_settings, resolve_configured_storage_root, resolve_user_data_dir, _sanitize_folder_token
                cfg = load_runtime_settings()
                configured_root = resolve_configured_storage_root(cfg)
                uname = cfg.get("username", "")
                if configured_root and uname:
                    u_dir = os.path.join(configured_root, _sanitize_folder_token(uname, default="user", allow_hyphen=False))
                    vault_candidates.append(os.path.join(u_dir, "credential.vault"))
                    candidates.append(os.path.join(u_dir, "credentials.txt"))
                if uname:
                    ud_dir = resolve_user_data_dir(uname)
                    vault_candidates.append(os.path.join(ud_dir, "credential.vault"))
            except Exception:
                pass
            try:
                from infrastructure.credential_vault import CredentialVault
                for vp in vault_candidates:
                    if os.path.exists(vp):
                        vdata = CredentialVault.load_vault(vp)
                        if vdata and vdata.get("username"):
                            self.entry_user.delete(0, "end")
                            self.entry_user.insert(0, str(vdata["username"]))
                            if vdata.get("password"):
                                self.entry_pwd.delete(0, "end")
                                self.entry_pwd.insert(0, str(vdata["password"]))
                            self.log("Saved encrypted credentials loaded.")
                            return
            except Exception:
                pass
            candidates.append(os.path.join(base_path, "credentials.txt"))
            for cred_path in candidates:
                if os.path.exists(cred_path):
                    with open(cred_path, "r", encoding="utf-8") as f:
                        lines = f.read().splitlines()
                        if lines:
                            saved_user = lines[0].strip()
                            self.entry_user.delete(0, "end")
                            self.entry_user.insert(0, saved_user)
                            if len(lines) > 1:
                                saved_pwd = lines[1].strip()
                                self.entry_pwd.delete(0, "end")
                                self.entry_pwd.insert(0, saved_pwd)
                            self.log("Saved username and password loaded.")
                    break
        except Exception:
            pass

    def enable_download_ui(self):
        self.entry_from.setEnabled(True)
        self.entry_to.setEnabled(True)
        self.btn_date_from.setEnabled(True)
        self.btn_date_to.setEnabled(True)
        self.sna_dropdown.setEnabled(True)
        self.threads_dropdown.setEnabled(True)
        self.btn_run.configure(state="normal", text="Start Download")
        self.btn_stop.setEnabled(False)

    def disable_all_ui(self):
        self.entry_user.setEnabled(False)
        self.entry_pwd.setEnabled(False)
        self.btn_treasury.configure(state="disabled")
        self.btn_fetch_ddo.configure(state="disabled")
        self.btn_fetch_local_ddo.configure(state="disabled")
        self.entry_from.setEnabled(False)
        self.entry_to.setEnabled(False)
        self.btn_date_from.setEnabled(False)
        self.btn_date_to.setEnabled(False)
        self.sna_dropdown.setEnabled(False)
        self.threads_dropdown.setEnabled(False)
        self.btn_run.configure(state="disabled")
        self.btn_retry.configure(state="disabled")
        self.btn_stop.setEnabled(False)
        for cb in self.ddo_widgets.values():
            cb.setEnabled(False)
        self.select_all_cb.setEnabled(False)

    def cancel_fetch(self):
        self.log("Cancellation requested by user...", tag="failed")
        self.abort_event.set()
        if hasattr(self, 'action_event'):
            self.action_event.set()
        self.safe_logout_session()
        if hasattr(self, 'active_browser') and self.active_browser:
            try:
                self.active_browser.close()
            except Exception:
                pass
            self.active_browser = None
        self.is_session_active = False
        def _cleanup():
            self.stop_browser_monitor = True
            self.btn_run.configure(state="normal", text="Start Download")
            self.btn_fetch_ddo.configure(state="normal", text="Fetch DDO from IFMIS")
            self.btn_fetch_local_ddo.configure(state="normal")
            self.btn_treasury.configure(state="normal")
            self.entry_user.setEnabled(True)
            self.entry_pwd.setEnabled(True)
            self.fetch_overlay.hide()
        self.after(0, _cleanup)

    def trigger_fetch_phase(self):
        user = self.entry_user.get()
        pwd = self.entry_pwd.get()
        
        if not user or not pwd:
            self.log("Error: Please enter Username and Password to fetch DDOs.", tag="failed")
            return

        self.btn_fetch_ddo.configure(state="disabled", text="Fetching from IFMIS...")
        self.btn_fetch_local_ddo.configure(state="disabled")
        self.btn_treasury.configure(state="disabled")
        self.entry_user.setEnabled(False)
        self.entry_pwd.setEnabled(False)
        
        # Show Fetch Progress Overlay in GUI thread
        self.after(0, lambda: [self.fetch_overlay.show(), self.fetch_overlay.raise_()])
        
        try:
            session_age = time.time() - getattr(self, 'last_login_time', 0)
            br = getattr(self, 'active_browser', None)
            br_alive = bool(br and br.is_connected()) if br else False
        except Exception:
            session_age = 999999
            br_alive = False
        is_active = getattr(self, 'is_session_active', False) and br_alive and session_age <= 1800

        if is_active:
            self.log(f"⚡ Reusing active IFMS browser session ({int(session_age)}s old) to fetch DDOs...")
            self.current_action = "REFETCH"
            self.action_event.set()
        else:
            if getattr(self, 'is_session_active', False) and not br_alive:
                self.log("⚠️ Previous browser session closed. Initiating fresh login...", tag="warning")
            elif getattr(self, 'is_session_active', False) and session_age > 1800:
                self.log("⚠️ Active session expired. Initiating fresh login...", tag="warning")
            self.is_session_active = False
            self.abort_event.set()
            if hasattr(self, 'action_event'):
                self.action_event.set()
            time.sleep(0.3) 
            
            self.abort_event.clear()
            self.action_event = threading.Event()
            self.action_event.clear()
            self.current_action = "FETCH"
            
            self.log("Launching browser for Fetch Phase...")
            self.start_browser_minimized_monitor()
            threading.Thread(target=self._playwright_state_machine, args=(user, pwd), daemon=True).start()

    def _get_pol_session_manager(self):
        try:
            from services.voucher_session_manager import session_manager
            if hasattr(self, 'api') and getattr(self.api, '_settings', None):
                session_manager.sync_storage_paths(self.api._settings)
            return session_manager
        except Exception:
            return None

    def _is_browser_dead(self, browser, page=None):
        try:
            if not browser or not browser.is_connected():
                return True
            if page is not None and page.is_closed():
                return True
            return False
        except Exception:
            return True

    def _clear_ifmis_server_lock(self, target_page):
        logout_urls = [
            "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=removeSessionIdFromMap",
            "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=logout",
            "https://ifmisprod.mptreasury.gov.in/IFMS/j_spring_security_logout",
        ]
        for l_url in logout_urls:
            try:
                target_page.goto(l_url, timeout=10000, wait_until="domcontentloaded")
                time.sleep(0.4)
            except Exception:
                pass
        try:
            target_page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/login.jsp", timeout=15000, wait_until="domcontentloaded")
            time.sleep(0.8)
        except Exception:
            pass

    def _persist_session_cookies(self, sm, context, storage_state_path=None):
        if sm and context:
            try:
                sm.save_storage_state(context)
                sm.sync_cookies_to_http()
            except Exception:
                pass
        if storage_state_path and context:
            try:
                os.makedirs(os.path.dirname(storage_state_path), exist_ok=True)
                context.storage_state(path=storage_state_path)
            except Exception:
                pass

    def _locate_login_page(self, context, default_page, timeout_s=15.0):
        """Find the open Playwright tab containing the IFMIS login form or portal lock message."""
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self.abort_event.is_set():
                return None, False
            candidates = []
            try:
                if default_page and not default_page.is_closed():
                    candidates.append(default_page)
            except Exception:
                pass
            try:
                for cp in context.pages:
                    if cp not in candidates:
                        candidates.append(cp)
            except Exception:
                pass

            for pg in candidates:
                try:
                    if pg.is_closed():
                        continue
                    if pg.locator("input[name='j_username']").count() > 0:
                        return pg, False
                    b_low = (pg.inner_text("body") or "").lower() if pg.locator("body").count() > 0 else ""
                    if "user is already logged" in b_low or "already logged" in b_low or "always make proper logout" in b_low:
                        return pg, True
                except Exception:
                    pass
            time.sleep(0.25)
        return None, False

    def _wait_out_portal_lock(self, sm=None, wait_seconds=20.0, elapsed_s=0.0, max_wait_s=340.0, prefix="", check_download_stop=False):
        """Wait in cancellable 0.5s steps while IFMIS auto-releases a 5-minute server user lock."""
        if sm is not None:
            try:
                sm._set_status("reauthenticating", f"Waiting for IFMIS 5-min user lock release ({int(elapsed_s)}s/{int(max_wait_s)}s)")
            except Exception:
                pass
        self.log(
            f"⏳ {prefix}IFMIS session lock still active ('User is already Logged-in'; portal clears locks after 5 min). "
            f"Waiting {int(wait_seconds)}s before retry (elapsed {int(elapsed_s)}s / {int(max_wait_s)}s)...",
            tag="warning",
        )
        end_at = time.time() + float(wait_seconds)
        while time.time() < end_at:
            if self.abort_event.is_set() or (check_download_stop and self.download_stop_event.is_set()):
                return False
            time.sleep(0.5)
        return True

    def _send_playwright_heartbeat(self, page):
        """Keep both client-side timers and server JSESSIONID alive cleanly from Playwright thread.
        Returns False if portal page has already fallen back to login/logout.
        """
        cur_u = (page.url or "").lower()
        if "login" in cur_u or "logout" in cur_u or "getuseridforotp" in cur_u:
            return False
        try:
            has_login_box = page.locator("input[name='j_username']").count() > 0
            if has_login_box:
                return False
            body_low = (page.inner_text("body") or "").lower() if page.locator("body").count() > 0 else ""
            if "always make proper logout" in body_low or "user is already logged" in body_low:
                return False
        except Exception:
            pass

        still_ok = page.evaluate("""async () => {
            try { if (typeof resetTimer === 'function') resetTimer(); } catch(e){}
            try { if (typeof extendSession === 'function') extendSession(); } catch(e){}
            try { if (typeof keepAlive === 'function') keepAlive(); } catch(e){}
            try {
                document.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, cancelable: true }));
                window.dispatchEvent(new Event('focus'));
            } catch(e){}
            try {
                const r = await fetch('ifms.htm?actionFlag=rnd-paymentOrderListForAG&elementId=10072358', { method: 'GET', cache: 'no-store' });
                const fu = (r && r.url ? r.url : '').toLowerCase();
                if (fu.includes('login') || fu.includes('logout')) return false;
            } catch(e){}
            return true;
        }""")
        return bool(still_ok)

    def _playwright_state_machine(self, user, pwd):
        import asyncio
        try:
            asyncio.set_event_loop(asyncio.new_event_loop())
        except Exception:
            pass
        self.is_session_active = True
        self.keep_browser_minimized_flag = False
        self._ui_completed_emitted = False
        self.update_progress(0.05)

        sm = self._get_pol_session_manager()
        if sm and user and pwd:
            try:
                sm.save_credentials(user, pwd)
            except Exception:
                pass

        using_cdp = False
        browser = None
        context = None
        page = None

        try:
            with sync_playwright() as p:
                if hasattr(self, 'active_browser') and self.active_browser:
                    try:
                        if not getattr(self, '_using_cdp_browser', False):
                            self.active_browser.close()
                    except Exception as _br_err:
                        print(f"[n5] Warning closing prior Playwright browser: {_br_err}")
                    self.active_browser = None

                self.update_progress(0.15)
                launch_kwargs = {
                    "headless": False,
                    "args": [
                        "--disable-background-timer-throttling",
                        "--disable-backgrounding-occluded-windows",
                        "--disable-renderer-backgrounding",
                        "--disable-blink-features=AutomationControlled"
                    ]
                }

                # Prefer persistent CDP Chrome instance (shared session & heartbeat across runs)
                browser_name = None
                if sm is not None:
                    try:
                        cdp_url, _, _ = sm.get_or_launch_cdp_browser(
                            headful=True,
                            log_cb=lambda m, lvl="info": self.log(m, tag="failed" if lvl == "error" else ("success" if lvl == "success" else "normal"))
                        )
                        if cdp_url:
                            browser = p.chromium.connect_over_cdp(cdp_url)
                            browser_name = "chrome (persistent CDP)"
                            using_cdp = True
                    except Exception as cdp_err:
                        self.log(f"ℹ️ CDP persistent Chrome unavailable ({str(cdp_err)[:60]}), using direct launch...")
                        browser = None
                        using_cdp = False

                # Fallback: try browsers in order: Chrome → Edge → Chromium
                if browser is None:
                    for attempt in [
                        ("chrome",   lambda: p.chromium.launch(channel="chrome",  **launch_kwargs)),
                        ("msedge",   lambda: p.chromium.launch(channel="msedge",  **launch_kwargs)),
                        ("chromium", lambda: p.chromium.launch(**launch_kwargs)),
                    ]:
                        try:
                            browser = attempt[1]()
                            browser_name = attempt[0]
                            break
                        except Exception:
                            continue

                if browser is None:
                    raise Exception("No browser (Chrome / Edge / Chromium) could be launched.")

                self._using_cdp_browser = using_cdp
                self.log(f"Browser launched: {browser_name}")
                self.active_browser = browser

                ctx_kwargs = {"accept_downloads": True, "no_viewport": True}
                saved_state = sm.get_valid_storage_state() if sm else None
                if saved_state and os.path.exists(saved_state):
                    ctx_kwargs["storage_state"] = saved_state

                context = browser.new_context(**ctx_kwargs)
                context.on("page", lambda pg: self.setup_network_logging(pg, "headed"))

                context.add_init_script("""
                    if (!window.opener) {
                        try { Object.defineProperty(window, 'opener', { get: () => window, configurable: true }); } catch(e) {}
                    }
                    Object.defineProperty(document, 'visibilityState', {
                        get: () => 'visible',
                        configurable: true
                    });
                    Object.defineProperty(document, 'hidden', {
                        get: () => false,
                        configurable: true
                    });
                    setInterval(() => {
                        if (!document.title.includes('IFMS_Automation_Browser_Instance')) {
                            document.title = document.title + ' - IFMS_Automation_Browser_Instance';
                        }
                    }, 500);
                """)

                context.set_default_timeout(120000)
                context.set_default_navigation_timeout(120000)

                page = context.new_page()
                self.active_page = page
                if sm:
                    sm._browser = browser
                    sm._context = context
                    sm._page = page
                    sm._playwright = p

                self.set_page_title(page)
                page.route("**/*", lambda route: route.abort() if route.request.resource_type in ["image", "stylesheet", "font", "media"] else route.continue_())

                # --- PHASE 1: LOGIN & OTP BYPASS ---
                self.update_progress(0.30)

                # Fast check if already logged in on IFMIS (never treat OTP or lock page as logged in)
                already_logged_in = False
                try:
                    self.log("Checking for active IFMS session...")
                    page.goto(
                        "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-paymentOrderListForAG&elementId=10072358",
                        timeout=15000,
                        wait_until="domcontentloaded"
                    )
                    time.sleep(0.8)
                    c_url = (page.url or "").lower()
                    b_txt = (page.inner_text("body") or "").lower() if page.locator("body").count() > 0 else ""
                    has_otp = ("getuseridforotp" in c_url) or (page.locator("#otpSpace, #txtOTP").count() > 0)
                    has_lock = ("user is already logged" in b_txt or "always make proper logout" in b_txt)
                    if ("ifms.htm" in c_url) and ("login" not in c_url) and ("logout" not in c_url) and not has_otp and not has_lock:
                        self.log("⚡ Active IFMS session detected! Bypassing login & reusing session.", tag="success")
                        already_logged_in = True
                        login_page = page
                except Exception as chk_err:
                    if self._is_browser_dead(browser, page):
                        raise Exception(f"Browser closed during session check: {chk_err}")

                if not already_logged_in:
                    page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/", wait_until="domcontentloaded", timeout=30000)
                    self.set_page_title(page)

                    login_page = None
                    for _ in range(120):
                        if self.abort_event.is_set() or self._is_browser_dead(browser, page):
                            break
                        for context_page in context.pages:
                            try:
                                if context_page.locator("input[name='j_username']").count() > 0:
                                    login_page = context_page
                                    break
                            except Exception:
                                pass
                        if login_page:
                            break
                        time.sleep(0.25)

                    # Check if pre-login page already shows 'User is already Logged-in' lock
                    if login_page and not self._is_browser_dead(browser, login_page):
                        try:
                            b_text = (login_page.inner_text("body") or "").lower()
                            if "user is already logged-in" in b_text or "already logged" in b_text or "always make proper logout" in b_text:
                                self.log("⚡ Portal lock notice detected ('User is already Logged-in'). Releasing server lock...", tag="warning")
                                self._clear_ifmis_server_lock(login_page)
                        except Exception:
                            pass

                if already_logged_in:
                    login_success = True
                    page = login_page
                    self.active_page = page
                    self.set_page_title(page)
                elif login_page:
                    login_attempts = 3
                    login_success = False
                    attempt = 0
                    lock_wait_start = None
                    max_lock_wait_s = 340.0
                    total_loops = 0

                    while attempt < login_attempts:
                        total_loops += 1
                        if self.abort_event.is_set():
                            break
                        if self._is_browser_dead(browser, login_page):
                            raise Exception("Browser window closed during login.")

                        self.log(f"Login attempt {attempt + 1}/{login_attempts}...")

                        if total_loops > 1:
                            try:
                                self.log("Reloading login page for a fresh captcha...")
                                login_page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/login.jsp", wait_until="domcontentloaded", timeout=30000)
                                login_page.wait_for_selector("input[name='j_username']", timeout=30000)
                            except Exception as reload_err:
                                if self._is_browser_dead(browser, login_page):
                                    raise Exception("Browser window closed while reloading login page.")
                                self.log(f"Warning: Failed to reload login page: {str(reload_err)}", tag="failed")

                        self.log(f"Filling credentials for user: {user}")
                        try:
                            login_page.fill("input[name='j_username']", user)
                            login_page.fill("input[name='j_password']", pwd)
                        except Exception as fill_err:
                            if self._is_browser_dead(browser, login_page):
                                raise Exception("Browser window closed while filling credentials.")
                            self.log(f"Warning: Failed to fill credentials: {str(fill_err)}", tag="failed")
                            attempt += 1
                            continue

                        try:
                            self.update_progress(0.45)
                            self.log("🤖 Waiting for client-side captcha to generate...")

                            login_page.wait_for_function("window.code && window.code.length >= 5", timeout=10000)
                            extracted_captcha = login_page.evaluate("() => window.code")

                            if extracted_captcha:
                                self.log(f"✅ Captcha successfully read: {extracted_captcha}", tag="success")
                                login_page.fill("#cpatchaTextBox", extracted_captcha)
                                login_page.locator("#cpatchaTextBox").dispatch_event("keyup")

                                self.log("🚀 Clicking Login button instantly...")
                                login_page.locator("#bnSub").click()
                            else:
                                self.log("⚠️ Captcha variable was empty. Falling back to manual entry.", tag="failed")
                                login_page.locator("#cpatchaTextBox").focus()

                        except Exception as captcha_err:
                            if self._is_browser_dead(browser, login_page):
                                raise Exception("Browser window closed during CAPTCHA solve.")
                            self.log(f"Warning: Failed to auto-bypass captcha: {str(captcha_err)}", tag="failed")
                            try:
                                login_page.locator("#cpatchaTextBox").focus()
                            except Exception:
                                pass

                        self.update_progress(0.55)
                        self.log("Waiting for server authentication response (OTP page)...")

                        # Poll authentication state so post-submit 'User is already Logged-in' or dead browser is caught in <2s instead of stalling 90s
                        poll_deadline = time.time() + 60.0
                        need_lock_clear = False
                        need_captcha_retry = False
                        while time.time() < poll_deadline:
                            if self.abort_event.is_set():
                                break
                            if self._is_browser_dead(browser, login_page):
                                raise Exception("Browser window closed while waiting for server authentication.")

                            try:
                                cur_url = (login_page.url or "").lower()
                                otp_visible = False
                                try:
                                    otp_visible = (
                                        ("getuseridforotp" in cur_url) or
                                        (login_page.locator("#otpSpace, #txtOTP").count() > 0 and login_page.locator("#otpSpace, #txtOTP").first.is_visible())
                                    )
                                except Exception:
                                    pass

                                if otp_visible:
                                    self.log("🔑 Auth cookies secured! Bypassing OTP page...", tag="success")
                                    try:
                                        login_page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getHomePage", wait_until="domcontentloaded", timeout=25000)
                                        time.sleep(0.5)
                                        login_page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-paymentOrderListForAG&elementId=10072358", wait_until="domcontentloaded", timeout=25000)
                                        time.sleep(0.4)
                                    except Exception:
                                        pass
                                    post_url = (login_page.url or "").lower()
                                    if "login" not in post_url and "getuseridforotp" not in post_url and "logout" not in post_url:
                                        login_success = True
                                        break
                                    # If bounced back to login, check body lock message below
                                    cur_url = post_url

                                dash_visible = False
                                try:
                                    dash_visible = (
                                        login_page.locator("xpath=//*[contains(text(), 'Receipt & Disbursement')] | //*[@id='tsryList']").count() > 0
                                        or ("actionflag=gethomepage" in cur_url)
                                        or ("actionflag=rnd-paymentorderlist" in cur_url)
                                    )
                                except Exception:
                                    pass

                                if dash_visible and "login" not in cur_url and "getuseridforotp" not in cur_url:
                                    self.log("✅ Logged in successfully! Reached dashboard page.", tag="success")
                                    login_success = True
                                    break

                                body_low = ""
                                try:
                                    body_low = (login_page.inner_text("body") or "").lower()
                                except Exception:
                                    pass

                                if "user is already logged" in body_low or "already logged-in" in body_low or "already logged in" in body_low or "always make proper logout" in body_low:
                                    self.log("⚡ Portal session lock detected after submit ('User is already Logged-in'). Clearing lock & retrying...", tag="warning")
                                    self._clear_ifmis_server_lock(login_page)
                                    need_lock_clear = True
                                    break

                                if "invalid captcha" in body_low or "incorrect captcha" in body_low or "invalid user" in body_low:
                                    self.log("⚠️ Portal rejected CAPTCHA or credentials on login page. Retrying...", tag="failed")
                                    need_captcha_retry = True
                                    break
                            except Exception:
                                pass
                            time.sleep(0.5)

                        if login_success:
                            break
                        if need_lock_clear:
                            if lock_wait_start is None:
                                # First lock hit: try immediate retry once (handles own stale JSESSIONID)
                                lock_wait_start = time.time()
                                continue
                            elapsed_lock = time.time() - lock_wait_start
                            if elapsed_lock < max_lock_wait_s:
                                if not self._wait_out_portal_lock(sm=sm, wait_seconds=20.0, elapsed_s=elapsed_lock, max_wait_s=max_lock_wait_s):
                                    break
                                continue
                            attempt += 1
                            continue
                        if not need_captcha_retry and not self.abort_event.is_set():
                            self.log(f"Warning: Login attempt {attempt + 1} timed out waiting for server authentication.", tag="failed")
                        attempt += 1

                    if not login_success and not self.abort_event.is_set():
                        self.log("Error: Failed to login after multiple attempts.", tag="failed")
                        raise Exception("Failed to login and reach OTP page after multiple attempts.")

                    page = login_page
                    self.active_page = page
                    self.set_page_title(page)
                else:
                    if self._is_browser_dead(browser, page):
                        raise Exception("Browser window closed before login form appeared.")
                    self.log("Warning: Could not find login fields. Navigate and login manually.", tag="failed")
                    page.wait_for_selector("xpath=//*[contains(text(), 'Receipt & Disbursement')] | //*[@id='tsryList']", timeout=300000)
                    try:
                        self.log("Navigating browser to main dashboard...")
                        page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getHomePage")
                    except Exception:
                        pass

                # Persist authenticated cookies & start background heartbeat immediately after login
                self.is_session_active = True
                self.last_login_time = time.time()
                self._persist_session_cookies(sm, context)
                if sm:
                    try:
                        sm._browser = browser
                        sm._context = context
                        sm._page = page
                        sm._start_heartbeat(http_only=True)
                        sm._set_status("active", "IFMIS POL session authenticated with heartbeat")
                    except Exception:
                        pass

                report_url = "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-paymentOrderListForAG&elementId=10072358"
                
                # ===========================================================
                # CONTINUOUS STATE MACHINE LOOP
                # ===========================================================
                last_ping_time = time.time()
                while not self.abort_event.is_set():
                    
                    # --- ACTION: FETCH DDO ---
                    if self.current_action in ["FETCH", "REFETCH"]:
                        self.keep_browser_minimized_flag = False
                        self.update_progress(0.65)
                        
                        fetch_attempts = 3
                        ddo_loaded = False
                        local_fallback = False
                        
                        while fetch_attempts > 0:
                            fetch_attempts -= 1
                            try:
                                self.update_progress(0.70)
                                self.log("Navigating to report query page...")
                                page.goto(report_url)
                                self.set_page_title(page)
                                
                                page.wait_for_selector("#tsryList", timeout=90000)
                                target_val_fetch = TREASURY_IDS.get(self.current_treasury, "")
                                if target_val_fetch:
                                    page.locator("#tsryList").select_option(value=target_val_fetch)
                                
                                self.log("Waiting for IFMS to load DDO list for selected Treasury (up to 30 seconds)...")
                                
                                ddo_loaded_on_portal = False
                                for step in range(300):
                                    if self.abort_event.is_set():
                                        break
                                    try:
                                        options_count = page.evaluate("document.querySelector('#ddoCode') ? document.querySelector('#ddoCode').options.length : 0")
                                        error_visible = page.evaluate("!!document.querySelector('#okbutton') && document.querySelector('#okbutton').offsetHeight > 0")
                                        
                                        if options_count > 1:
                                            ddo_loaded_on_portal = True
                                            break
                                            
                                        if error_visible:
                                            self.log("Technical error page detected. Clicking OK...", tag="failed")
                                            page.locator("#okbutton").click()
                                            page.wait_for_timeout(1000)
                                            if target_val_fetch:
                                                page.locator("#tsryList").select_option(value=target_val_fetch)
                                    except Exception:
                                        pass
                                        
                                    progress_val = 0.70 + 0.25 * (step / 300.0)
                                    self.update_progress(progress_val)
                                    time.sleep(0.1)
                                    
                                if not ddo_loaded_on_portal:
                                    self.log("Unable to fetch DDO list from portal within 30 seconds. Falling back to local ddo.txt...", tag="skipped")
                                    local_fallback = True
                                    break
                                    
                                ddo_loaded = True
                                break
                                
                            except Exception as fe:
                                self.log(f"Warning: Fetch attempt failed: {str(fe)}", tag="failed")
                                error_detected = False
                                try:
                                    if page.locator("#okbutton").count() > 0 and page.locator("#okbutton").is_visible():
                                        error_detected = True
                                    elif "Your request cannot be currently processed" in page.content():
                                        error_detected = True
                                except Exception:
                                    pass

                                if error_detected:
                                    try:
                                        page.locator("#okbutton").click()
                                    except Exception:
                                        pass
                                    page.wait_for_timeout(2000)
                                    
                                if fetch_attempts > 0:
                                    page.wait_for_timeout(3000)
                                    continue
                                else:
                                    local_fallback = True
                                    break

                        if local_fallback:
                            local_ddos = self.load_ddos_from_local(self.current_treasury)
                            if local_ddos:
                                self.log(f"Successfully loaded {len(local_ddos)} DDOs from local ddo.txt.", tag="success")
                                self.update_progress(1.0, "100%")
                                self.after(0, lambda d=local_ddos: self._populate_ddos(d))
                                self.after(0, self.fetch_overlay.hide)
                                try:
                                    page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getHomePage")
                                except Exception:
                                    pass
                                self.keep_browser_minimized_flag = False
                                self.current_action = "WAIT"
                                continue
                            else:
                                self.log("Error: Local ddo.txt fallback failed (file not found or empty for this treasury).", tag="failed")
                                self.update_progress(0.0, "0%")
                                self.after(0, self.fetch_overlay.hide)
                                self.keep_browser_minimized_flag = False
                                self.current_action = "WAIT"
                                self.after(0, lambda: [
                                     self.btn_fetch_ddo.configure(state="normal", text="Fetch DDO from IFMIS"),
                                     self.btn_fetch_local_ddo.configure(state="normal"),
                                     self.btn_treasury.configure(state="normal")
                                 ])
                                continue

                        if not ddo_loaded:
                            self.log("Error: Failed to load DDO list after multiple attempts.", tag="failed")
                            self.update_progress(0.0, "0%")
                            self.after(0, self.fetch_overlay.hide)
                            try:
                                page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getHomePage")
                            except Exception:
                                pass
                            self.keep_browser_minimized_flag = False
                            self.current_action = "WAIT"
                            self.after(0, lambda: [
                                self.btn_fetch_ddo.configure(state="normal", text="Fetch DDO from IFMIS"),
                                self.btn_fetch_local_ddo.configure(state="normal"),
                                self.btn_treasury.configure(state="normal")
                            ])
                            continue
                        
                        options_text = page.evaluate("""
                            Array.from(document.querySelector('#ddoCode').options).map(opt => opt.text)
                        """)
                        
                        fetched_ddos = [opt.strip() for opt in options_text if opt.strip() and "Select" not in opt and "----" not in opt]

                        if not fetched_ddos:
                            self.log("Portal DDO list was empty. Falling back to local ddo.txt...", tag="skipped")
                            local_ddos = self.load_ddos_from_local(self.current_treasury)
                            if local_ddos:
                                self.log(f"Successfully loaded {len(local_ddos)} DDOs from local ddo.txt.", tag="success")
                                self.update_progress(1.0, "100%")
                                self.after(0, lambda d=local_ddos: self._populate_ddos(d))
                            else:
                                self.log("Error: Failed to parse DDOs from portal, and local fallback failed.", tag="failed")
                                self.update_progress(0.0, "0%")
                                self.after(0, lambda: [
                                    self.btn_fetch_ddo.configure(state="normal", text="Fetch DDO from IFMIS"),
                                    self.btn_fetch_local_ddo.configure(state="normal"),
                                    self.btn_treasury.configure(state="normal")
                                ])
                            self.after(0, self.fetch_overlay.hide)
                            self.keep_browser_minimized_flag = False
                            self.current_action = "WAIT"
                            continue

                        self.log(f"Success: Successfully fetched {len(fetched_ddos)} DDOs.", tag="success")
                        self.update_progress(1.0, "100%")
                        self.after(0, lambda f=fetched_ddos: self._populate_ddos(f))
                        self.after(0, self.fetch_overlay.hide)
                        
                        self.is_session_active = True
                        self.last_login_time = time.time()
                        try:
                            storage_state_path = os.path.join(self.get_downloader_folder(), "session_state.json")
                            self._persist_session_cookies(sm, context, storage_state_path)
                            self.log("🔑 Authenticated session state secured.")
                        except Exception as s_err:
                            pass

                        self.keep_browser_minimized_flag = False
                        self.current_action = "WAIT"
                    
                    # --- ACTION: IDLE WAIT ---
                    elif self.current_action == "WAIT":
                        self.log("\n==============================================")
                        self.log("🟢 BROWSER IS ACTIVE AND HEARTBEAT KEEPALIVE RUNNING.")
                        self.log("1. Select your target DDOs in the checklist.")
                        self.log("2. Fill out the From/To Dates and Type.")
                        self.log("3. Click 'Start Download' below.")
                        self.log("⚠️ Do NOT close the browser window or log out!")
                        self.log("==============================================\n")
                        
                        self.action_event.clear()
                        while not self.action_event.is_set():
                            time.sleep(0.5)
                            if self.abort_event.is_set():
                                self.log("Sequence aborted by user.")
                                return
                            
                            # Check if headed browser was closed by the user or session expired
                            try:
                                if page.is_closed() or not browser.is_connected():
                                    self.log("⚠️ Browser window was closed. Exiting automation session...", tag="failed")
                                    self.is_session_active = False
                                    return
                                current_url = page.url
                                if "login" in current_url.lower() or "session" in current_url.lower() or page.locator("input[name='j_username']").count() > 0:
                                    self.log("⚠️ IFMIS Portal logged out. Exiting automation session...", tag="failed")
                                    self.is_session_active = False
                                    return
                            except Exception:
                                self.log("⚠️ Browser connection lost. Exiting automation session...", tag="failed")
                                self.is_session_active = False
                                return
                            
                            # Heartbeat keep-alive every 40 seconds (keeps IFMIS timer + JSESSIONID active)
                            if time.time() - last_ping_time >= 40:
                                last_ping_time = time.time()
                                try:
                                    ok_hb = self._send_playwright_heartbeat(page)
                                    if ok_hb:
                                        self.last_login_time = time.time()
                                    else:
                                        self.log("⚠️ IFMIS Portal logged out during idle wait. Exiting automation session...", tag="failed")
                                        self.is_session_active = False
                                        return
                                except Exception as ping_err:
                                    try:
                                        page.goto(report_url, timeout=20000, wait_until="domcontentloaded")
                                        self.last_login_time = time.time()
                                    except Exception:
                                        self.log(f"Warning: Heartbeat keep-alive failed: {str(ping_err)}")
                    
                    # --- ACTION: START DOWNLOAD ---
                    elif self.current_action == "DOWNLOAD":
                        self.action_event.clear()
                        params = self.download_params

                        try:
                            self.log("🚀 Resuming session for automation processing...")
                            self.session_expired = False
                            self.after(0, self.maximize_browser_window)
                            
                            is_retry = params.get('is_retry', False)
                            is_excel = params.get('is_excel', False)

                            if is_excel:
                                import calendar
                                tasks = []
                                excel_tasks_list = self.download_params.get("excel_tasks") or getattr(self, 'excel_tasks', None) or []
                                
                                groups = {}
                                for row in excel_tasks_list:
                                    try_cd = str(row.get("TRY_CD", "")).strip()
                                    try:
                                        month = int(row.get("MONTH", 0))
                                        year = int(row.get("YEAR", 0))
                                    except (ValueError, TypeError):
                                        continue
                                    ddo_cd = str(row.get("DDO_CD", "")).strip()
                                    if not try_cd or not month or not year or not ddo_cd:
                                        continue
                                    grp_key = (try_cd, month, year)
                                    if grp_key not in groups:
                                        groups[grp_key] = []
                                    groups[grp_key].append(ddo_cd)
                                
                                total_steps = len(excel_tasks_list)
                                self.global_downloaded_count = 0
                                self.global_skipped_count = 0
                                self.global_failed_count = 0
                                self.failed_ddos_list = []
                                self.global_step_counter = 0
                                self.global_total_steps = total_steps
                                
                                storage_state_path = os.path.join(self.get_downloader_folder(), "session_state.json")
                                self.log("Saving main browser authenticated session...")
                                self._persist_session_cookies(sm, context, storage_state_path)

                                # Execute deferred summary cleanups ONLY after login is 100% verified & saved
                                if getattr(self, 'pending_clean_skipped', False):
                                    self.pending_clean_skipped = False
                                    try:
                                        excel_download_dir = os.path.join(self.get_downloader_folder(), "POL")
                                        s_path = os.path.join(excel_download_dir, "Success_Summary.txt")
                                        if os.path.exists(s_path):
                                            s_lines = []
                                            c_count = 0
                                            with open(s_path, "r", encoding="utf-8") as rf:
                                                for line in rf:
                                                    clean_line = re.sub(r"^\[\d{2}:\d{2}:\d{2}\]\s*", "", line.strip()).strip()
                                                    if clean_line.startswith("SKIPPED:"):
                                                        c_count += 1
                                                    else:
                                                        s_lines.append(line if line.endswith("\n") else line + "\n")
                                            with open(s_path, "w", encoding="utf-8") as wf:
                                                wf.writelines(s_lines)
                                            self.log(f"Cleaned {c_count} skipped record(s) from summary file for re-download.", tag="warning")
                                    except Exception as e:
                                        self.log(f"Warning: Failed to update summary file: {e}")

                                if getattr(self, 'pending_clean_failed', False):
                                    self.pending_clean_failed = False
                                    try:
                                        excel_download_dir = os.path.join(self.get_downloader_folder(), "POL")
                                        f_path = os.path.join(excel_download_dir, "Failed_Summary.txt")
                                        if os.path.exists(f_path):
                                            with open(f_path, "w", encoding="utf-8") as wf:
                                                wf.write("=== FAILED SUMMARY ===\n")
                                            self.log("Cleared Failed_Summary.txt for retry after login verification.", tag="warning")
                                    except Exception as e:
                                        self.log(f"Warning: Failed to reset Failed_Summary.txt: {e}")
                                
                                self.log("💓 Keeping persistent browser & heartbeat active in background during HTTP downloads...")
                                self.keep_browser_minimized_flag = True
                                self.is_session_active = True
                                self.last_login_time = time.time()
                                
                                excel_download_dir = os.path.join(self.get_downloader_folder(), "POL")
                                os.makedirs(excel_download_dir, exist_ok=True)
                                
                                success_summary_path = os.path.join(excel_download_dir, "Success_Summary.txt")
                                failed_summary_path = os.path.join(excel_download_dir, "Failed_Summary.txt")
                                
                                completed_excel_files = set()
                                completed_ddo_keys = set()
                                if os.path.exists(success_summary_path):
                                    try:
                                        with open(success_summary_path, "r", encoding="utf-8") as rf:
                                            for line in rf:
                                                line_str = line.strip()
                                                clean_line = re.sub(r"^\[\d{2}:\d{2}:\d{2}\]\s*", "", line_str).strip()
                                                if clean_line and not clean_line.startswith("==="):
                                                    fname = clean_line
                                                    if fname.startswith("SUCCESS:"):
                                                        fname = fname[len("SUCCESS:"):].strip()
                                                    elif fname.startswith("SKIPPED:"):
                                                        fname = fname[len("SKIPPED:"):].strip()
                                                    fname = re.sub(r'\s*\((?:No Records Found|Error:).*?\)\s*$', '', fname).strip()
                                                    completed_excel_files.add(fname)

                                                    # Extract numeric DDO Code & Month_Year key for 100% resilient matching
                                                    m_key = re.search(r'(\d{9,10}).*?_(\d{2}_\d{4})\.xlsx', fname)
                                                    if m_key:
                                                        completed_ddo_keys.add((m_key.group(1), m_key.group(2)))
                                    except Exception:
                                        pass
                                            
                                if not os.path.exists(success_summary_path):
                                    with open(success_summary_path, "w", encoding="utf-8") as f:
                                        f.write("=== SUCCESS & SKIPPED SUMMARY ===\n")
                                        
                                if not os.path.exists(failed_summary_path):
                                    with open(failed_summary_path, "w", encoding="utf-8") as f:
                                        f.write("=== FAILED SUMMARY ===\n")
                                
                                for (try_cd, month, year), ddos in groups.items():
                                    t_key = self.find_treasury_key(try_cd)
                                    if not t_key:
                                        self.log(f"Warning: Treasury code '{try_cd}' not found in treasury mapping. Skipping {len(ddos)} task(s).", tag="failed")
                                        continue
                                    target_val = TREASURY_IDS[t_key]
                                    parts_k = t_key.split("-")
                                    short_code = parts_k[1].strip() if len(parts_k) >= 2 else try_cd
                                    clean_treasury = parts_k[-1].replace(" Treasury", "").replace(" TREASURY", "").replace(" District", "").replace(" Office", "").strip() if len(parts_k) >= 3 else t_key
                                    
                                    last_day = calendar.monthrange(year, month)[1]
                                    seg_from = f"01/{month:02d}/{year}"
                                    seg_to = f"{last_day:02d}/{month:02d}/{year}"
                                    month_year = f"{month:02d}_{year}"
                                        
                                    master_ddo_map = self.load_all_local_ddo_map()
                                    for ddo_cd_raw in ddos:
                                        clean_code = ddo_cd_raw.split('-')[0].strip() if '-' in ddo_cd_raw else ddo_cd_raw.strip()
                                        exact_ddo_name = master_ddo_map.get(clean_code, ddo_cd_raw)
                                        
                                        parts_ddo = [p.strip() for p in re.split(r"\s*-\s*", exact_ddo_name, 1)]
                                        ddo_clean_str = f"{parts_ddo[0]}-{parts_ddo[1]}" if len(parts_ddo) == 2 else exact_ddo_name.strip()
                                        ddo_clean_str = re.sub(r'[\\/*?:"<>|]', "", ddo_clean_str)
                                        expected_fname = f"POL_{short_code}_{ddo_clean_str}_{month_year}.xlsx"
                                        
                                        if expected_fname in completed_excel_files or (clean_code, month_year) in completed_ddo_keys:
                                            self.log(f"Skipping: {clean_code}_{month_year} (Found in Summary)", tag="skipped")
                                            with self.stats_lock:
                                                self.global_skipped_count += 1
                                                self.after(0, lambda c=self.global_skipped_count: self.lbl_skipped.configure(text=f"Skipped: {c}"))
                                                self.global_step_counter += 1
                                                progress_val = self.global_step_counter / self.global_total_steps if self.global_total_steps > 0 else 1.0
                                                self.after(0, lambda pv=progress_val: [self.progress_bar.set(pv), self.pct_label.configure(text=f"{int(pv * 100)}%")])
                                            continue
                                            
                                        is_ctb = "CTB" in short_code.upper() or "CTB" in try_cd.upper() or "054" in t_key or "CTB" in clean_treasury.upper()
                                        tasks.append({
                                            "ddo_name": exact_ddo_name,
                                            "seg_from": seg_from,
                                            "seg_to": seg_to,
                                            "month_year": month_year,
                                            "download_dir": excel_download_dir,
                                            "success_path": success_summary_path,
                                            "failed_path": failed_summary_path,
                                            "clean_treasury": clean_treasury,
                                            "short_code": short_code,
                                            "target_val": target_val,
                                            "sna_val": "0" if is_ctb else "1",
                                            "is_excel": True
                                        })
                            else:
                                selected_ddos = params['ddos']
                                from_date = params['from_date']
                                to_date = params['to_date']
                                sna_val = params['sna_val']
                                clean_treasury = params['clean_treasury']
                                treasury_name = params['treasury_name']
                                
                                is_ctb = "CTB" in clean_treasury.upper() or "054" in treasury_name or "CTB" in treasury_name.upper()
                                if is_ctb:
                                    sna_val = "0"

                                date_segments = split_date_range_by_months(from_date, to_date)
                                self.log(f"... Date range split into {len(date_segments)} month segment(s).")
                                
                                total_ddos = len(selected_ddos)
                                
                                # Re-calculate steps and counters based on retry mode (persistent stats)
                                if is_retry:
                                    failed_combinations = params.get('failed_combinations', set())
                                    total_steps = len(failed_combinations)
                                    try:
                                        downloaded_count = int(self.lbl_downloaded.text().split(':')[-1].strip())
                                        skipped_count = int(self.lbl_skipped.text().split(':')[-1].strip())
                                    except Exception:
                                        downloaded_count = 0
                                        skipped_count = 0
                                    failed_count = 0
                                    self.after(0, lambda: self.lbl_failed.setText("Failed: 0"))
                                else:
                                    total_steps = len(date_segments) * total_ddos
                                    downloaded_count = 0
                                    skipped_count = 0
                                    failed_count = 0

                                self.global_downloaded_count = downloaded_count
                                self.global_skipped_count = skipped_count
                                self.global_failed_count = failed_count
                                self.failed_ddos_list = []
                                self.global_step_counter = 0
                                self.global_total_steps = total_steps
                                storage_state_path = os.path.join(self.get_downloader_folder(), "session_state.json")
                                self.log("Saving main browser authenticated session...")
                                self._persist_session_cookies(sm, context, storage_state_path)

                                # Keep persistent browser & heartbeat alive in background during HTTP downloads
                                self.log("💓 Keeping persistent browser & heartbeat active in background during HTTP downloads...")
                                self.keep_browser_minimized_flag = True
                                self.is_session_active = True
                                self.last_login_time = time.time()

                                tasks = []
                                for seg_idx, (seg_from, seg_to) in enumerate(date_segments):
                                    try:
                                        d, m, y = seg_from.split('/')
                                        month_year = f"{m}_{y}"
                                    except ValueError:
                                        month_year = seg_from.replace('/', '_')

                                    user_data_dir = self.get_downloader_folder()
                                    short_code = treasury_name.split("-")[1].strip()
                                    download_dir = os.path.join(user_data_dir, f"POL_{short_code}_{month_year}")
                                    os.makedirs(download_dir, exist_ok=True)

                                    success_path = os.path.join(download_dir, f"Success_Summary_{short_code}_{month_year}.txt")
                                    failed_path = os.path.join(download_dir, f"Failed_Summary_{short_code}_{month_year}.txt")

                                    completed_ddos = set()
                                    if os.path.exists(success_path):
                                        try:
                                            with open(success_path, "r", encoding="utf-8") as rf:
                                                for line in rf:
                                                    line_str = line.strip()
                                                    clean_line = re.sub(r"^\[\d{2}:\d{2}:\d{2}\]\s*", "", line_str).strip()
                                                    if clean_line.startswith("SUCCESS:"):
                                                        ddo = clean_line[len("SUCCESS:"):].strip()
                                                        completed_ddos.add(ddo)
                                                    elif clean_line.startswith("SKIPPED:"):
                                                        ddo = clean_line[len("SKIPPED:"):].strip()
                                                        ddo_clean = re.sub(r"\s*\([^)]*\)\s*$", "", ddo).strip()
                                                        completed_ddos.add(ddo_clean)
                                        except Exception as e:
                                            self.log(f"Warning: Could not read Success Summary: {str(e)}", tag="failed")

                                    if not os.path.exists(success_path):
                                        with open(success_path, "w", encoding="utf-8") as f:
                                            f.write(f"=== SUCCESS & SKIPPED SUMMARY ({treasury_name} - {seg_from} to {seg_to}) ===\n")
                                    elif is_retry:
                                        with open(success_path, "a", encoding="utf-8") as f:
                                            f.write(f"\n=== RETRY RUN ({time.strftime('%H:%M:%S')}) ===\n")

                                    with open(failed_path, "w", encoding="utf-8") as f:
                                        pass

                                    if is_retry:
                                        failed_combinations = params.get('failed_combinations', set())
                                        segment_has_failures = any((ddo, month_year) in failed_combinations for ddo in selected_ddos)
                                        if not segment_has_failures:
                                            continue

                                    for exact_ddo_name in selected_ddos:
                                        if is_retry:
                                            failed_combinations = params.get('failed_combinations', set())
                                            if (exact_ddo_name, month_year) not in failed_combinations:
                                                continue

                                        if exact_ddo_name in completed_ddos:
                                            self.log(f"Skipping: {exact_ddo_name[:20]} (Found in Success Summary)", tag="skipped")
                                            with self.stats_lock:
                                                self.global_skipped_count += 1
                                                self.after(0, lambda c=self.global_skipped_count: self.lbl_skipped.configure(text=f"Skipped: {c}"))
                                                self.global_step_counter += 1
                                                progress_val = self.global_step_counter / self.global_total_steps if self.global_total_steps > 0 else 1.0
                                                self.after(0, lambda pv=progress_val: [self.progress_bar.set(pv), self.pct_label.configure(text=f"{int(pv * 100)}%")])
                                            continue

                                        tasks.append({
                                            "ddo_name": exact_ddo_name,
                                            "seg_from": seg_from,
                                            "seg_to": seg_to,
                                            "month_year": month_year,
                                            "download_dir": download_dir,
                                            "success_path": success_path,
                                            "failed_path": failed_path,
                                            "clean_treasury": clean_treasury,
                                            "short_code": short_code
                                        })

                            if len(tasks) == 0:
                                self.log("✨ All selected reports already downloaded. Task Completed.", tag="success")
                                self._ui_completed_emitted = True
                                def _enable_ui_success_direct():
                                    self.failed_ddos_list = []
                                    self.btn_run.configure(state="normal", text="Start Download")
                                    self.btn_retry.configure(state="disabled", text="Retry Failed (0)")
                                    self.btn_stop.setEnabled(False)
                                self.after(0, _enable_ui_success_direct)
                            else:
                                self._ui_completed_emitted = False
                                import queue
                                task_queue = queue.Queue()
                                for t in tasks:
                                    task_queue.put(t)

                                progress_val = self.global_step_counter / self.global_total_steps if self.global_total_steps > 0 else 1.0
                                self.after(0, lambda pv=progress_val: [self.progress_bar.set(pv), self.pct_label.configure(text=f"{int(pv * 100)}%")])

                                num_workers = int(self.threads_dropdown.currentText())
                                if len(tasks) < num_workers:
                                    num_workers = len(tasks)

                                self.log(f"Spawning {num_workers} parallel download worker(s)...")

                                target_val = TREASURY_IDS.get(self.current_treasury, "")
                                worker_threads = []
                                for i in range(num_workers):
                                    t = threading.Thread(
                                        target=self.download_worker_loop,
                                        args=(task_queue, storage_state_path, i + 1, target_val),
                                        daemon=True
                                    )
                                    worker_threads.append(t)
                                    t.start()

                                # Wait for all worker threads while sending periodic heartbeat pings and handling auto re-login
                                last_dl_hb = time.time()
                                while any(t.is_alive() for t in worker_threads):
                                    if self.abort_event.is_set() or self.download_stop_event.is_set():
                                        break

                                    if time.time() - last_dl_hb >= 45 and not getattr(self, "needs_relogin", False):
                                        last_dl_hb = time.time()
                                        try:
                                            if not self._is_browser_dead(browser, page):
                                                ok_hb = self._send_playwright_heartbeat(page)
                                                if ok_hb:
                                                    self.last_login_time = time.time()
                                                else:
                                                    self.log("⚠️ Browser heartbeat detected logged-out portal state. Triggering auto re-login...", tag="warning")
                                                    with getattr(self, "relogin_lock", threading.Lock()):
                                                        self.relogin_succeeded = False
                                                        self.needs_relogin = True
                                        except Exception:
                                            pass

                                    # Check for background auto re-login trigger
                                    if getattr(self, "needs_relogin", False) and not self.abort_event.is_set() and not self.download_stop_event.is_set():
                                        self.log("🔄 [Auto Re-login] Session expired during batch download. Refreshing IFMS authentication...", tag="warning")
                                        relogin_success = False
                                        relog_page = page

                                        # Step 1: Clear IFMIS server session locks across all 3 endpoints
                                        try:
                                            self.log("[Auto Re-login] Clearing IFMIS server session locks...")
                                            self._clear_ifmis_server_lock(page)
                                        except Exception:
                                            pass

                                        # Step 2: Auto Re-login loop (waits cleanly up to 5m40s if IFMIS holds a 5-min server lock)
                                        r_attempt = 0
                                        r_loops = 0
                                        relog_lock_start = None
                                        max_relog_lock_s = 340.0
                                        while r_attempt < 5:
                                            r_loops += 1
                                            if self.abort_event.is_set() or self.download_stop_event.is_set():
                                                break
                                            if self._is_browser_dead(browser, page):
                                                self.log("🚨 [Auto Re-login] Browser connection closed.", tag="failed")
                                                break
                                            hit_server_lock = False
                                            try:
                                                # Close extra popup tabs accumulated from portal scripts before navigating
                                                try:
                                                    for extra_pg in list(context.pages):
                                                        if extra_pg != page and not extra_pg.is_closed():
                                                            extra_pg.close()
                                                except Exception:
                                                    pass

                                                self.log(f"[Auto Re-login] Attempt {r_attempt + 1}/5: Navigating to IFMS login page...")
                                                try:
                                                    cur_pg_url = (page.url or "").lower()
                                                    need_nav = (
                                                        r_loops > 1
                                                        or "login.jsp" not in cur_pg_url
                                                        or page.locator("input[name='j_username']").count() == 0
                                                    )
                                                except Exception:
                                                    need_nav = True

                                                if need_nav:
                                                    page.goto("https://ifmisprod.mptreasury.gov.in/IFMS/login.jsp", wait_until="domcontentloaded", timeout=30000)

                                                # Locate active login tab (supports both direct login.jsp and getLoginWindow popup)
                                                found_pg, lock_found = self._locate_login_page(context, page, timeout_s=15.0)
                                                if lock_found and found_pg:
                                                    self.log("⚡ [Auto Re-login] Portal lock notice detected ('User is already Logged-in'). Clearing server lock...", tag="warning")
                                                    self._clear_ifmis_server_lock(found_pg)
                                                    found_pg, lock_found = self._locate_login_page(context, found_pg, timeout_s=15.0)

                                                if not found_pg or lock_found:
                                                    hit_server_lock = bool(lock_found)
                                                    raise Exception("Login form (j_username) did not load cleanly")

                                                relog_page = found_pg
                                                relog_page.wait_for_selector("input[name='j_username']", timeout=15000)
                                                relog_page.fill("input[name='j_username']", user)
                                                relog_page.fill("input[name='j_password']", pwd)

                                                # Captcha bypass
                                                try:
                                                    relog_page.wait_for_function("window.code && window.code.length >= 5", timeout=10000)
                                                    c_code = str(relog_page.evaluate("() => window.code") or "").strip()
                                                    if c_code:
                                                        relog_page.fill("#cpatchaTextBox", c_code)
                                                        relog_page.locator("#cpatchaTextBox").dispatch_event("keyup")
                                                        relog_page.locator("#bnSub").click()
                                                    else:
                                                        relog_page.locator("#bnSub").click()
                                                except Exception:
                                                    try:
                                                        relog_page.locator("#bnSub").click()
                                                    except Exception:
                                                        pass

                                                # Poll for OTP bypass, Dashboard, or post-submit lock/rejection
                                                relog_deadline = time.time() + 45.0
                                                while time.time() < relog_deadline:
                                                    if self.abort_event.is_set() or self.download_stop_event.is_set() or self._is_browser_dead(browser, relog_page):
                                                        break
                                                    # Scan both relog_page and any spawned popup page in context
                                                    scan_pages = [relog_page] + [cp for cp in context.pages if cp != relog_page and not cp.is_closed()]
                                                    should_break_attempt = False
                                                    for sp in scan_pages:
                                                        try:
                                                            c_u = (sp.url or "").lower()
                                                            otp_vis = False
                                                            try:
                                                                otp_vis = (
                                                                    "getuseridforotp" in c_u
                                                                    or (sp.locator("#otpSpace, #txtOTP").count() > 0 and sp.locator("#otpSpace, #txtOTP").first.is_visible())
                                                                )
                                                            except Exception:
                                                                pass
                                                            if otp_vis:
                                                                try:
                                                                    sp.goto("https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getHomePage", wait_until="domcontentloaded", timeout=25000)
                                                                    time.sleep(0.5)
                                                                    sp.goto(report_url, wait_until="domcontentloaded", timeout=25000)
                                                                    time.sleep(0.4)
                                                                except Exception:
                                                                    pass
                                                                post_u = (sp.url or "").lower()
                                                                if "login" not in post_u and "getuseridforotp" not in post_u and "logout" not in post_u:
                                                                    relog_page = sp
                                                                    relogin_success = True
                                                                    break
                                                                c_u = post_u

                                                            dash_vis = False
                                                            try:
                                                                dash_vis = (
                                                                    sp.locator("xpath=//*[contains(text(), 'Receipt & Disbursement')] | //*[@id='tsryList']").count() > 0
                                                                    or ("actionflag=gethomepage" in c_u)
                                                                    or ("actionflag=rnd-paymentorderlist" in c_u)
                                                                )
                                                            except Exception:
                                                                pass
                                                            if dash_vis and "login" not in c_u and "getuseridforotp" not in c_u and "logout" not in c_u:
                                                                relog_page = sp
                                                                relogin_success = True
                                                                break

                                                            b_txt = ""
                                                            try:
                                                                b_txt = (sp.inner_text("body") or "").lower()
                                                            except Exception:
                                                                pass
                                                            if "user is already logged" in b_txt or "already logged" in b_txt or "always make proper logout" in b_txt:
                                                                self.log("⚡ [Auto Re-login] Portal session lock detected after submit. Clearing lock & retrying...", tag="warning")
                                                                self._clear_ifmis_server_lock(sp)
                                                                hit_server_lock = True
                                                                should_break_attempt = True
                                                                break
                                                            if "invalid captcha" in b_txt or "incorrect captcha" in b_txt or "invalid user" in b_txt:
                                                                self.log("⚠️ [Auto Re-login] Portal rejected CAPTCHA or credentials. Retrying...", tag="failed")
                                                                should_break_attempt = True
                                                                break
                                                        except Exception:
                                                            pass
                                                    if relogin_success or should_break_attempt:
                                                        break
                                                    time.sleep(0.5)
                                                if relogin_success:
                                                    break
                                                if hit_server_lock:
                                                    if relog_lock_start is None:
                                                        relog_lock_start = time.time()
                                                        continue
                                                    elapsed_rl = time.time() - relog_lock_start
                                                    if elapsed_rl < max_relog_lock_s:
                                                        if not self._wait_out_portal_lock(sm=sm, wait_seconds=20.0, elapsed_s=elapsed_rl, max_wait_s=max_relog_lock_s, prefix="[Auto Re-login] ", check_download_stop=True):
                                                            break
                                                        continue
                                                r_attempt += 1
                                            except Exception as relog_err:
                                                if hit_server_lock:
                                                    if relog_lock_start is None:
                                                        relog_lock_start = time.time()
                                                        continue
                                                    elapsed_rl = time.time() - relog_lock_start
                                                    if elapsed_rl < max_relog_lock_s:
                                                        if not self._wait_out_portal_lock(sm=sm, wait_seconds=20.0, elapsed_s=elapsed_rl, max_wait_s=max_relog_lock_s, prefix="[Auto Re-login] ", check_download_stop=True):
                                                            break
                                                        continue
                                                self.log(f"[Auto Re-login] Attempt {r_attempt + 1} failed: {relog_err}. Retrying in 5 seconds...", tag="failed")
                                                r_attempt += 1
                                                time.sleep(5)

                                        with getattr(self, "relogin_lock", threading.Lock()):
                                            if relogin_success:
                                                try:
                                                    page = relog_page
                                                    self.active_page = page
                                                    self.set_page_title(page)
                                                    if sm:
                                                        sm._page = page
                                                        sm._set_status("active", "IFMIS POL session recovered via Auto Re-login")
                                                    self._persist_session_cookies(sm, context, storage_state_path)
                                                    self.last_login_time = time.time()
                                                    self.session_expired = False
                                                    self.relogin_succeeded = True
                                                    self.session_generation = getattr(self, "session_generation", 0) + 1
                                                    self.log("✅ [Auto Re-login] Fresh session cookies secured! Resuming worker threads...", tag="success")
                                                except Exception as st_err:
                                                    self.relogin_succeeded = False
                                                    self.session_expired = True
                                                    self.download_stop_event.set()
                                                    self.log(f"Warning saving refreshed state: {st_err}", tag="failed")
                                            else:
                                                self.relogin_succeeded = False
                                                self.session_expired = True
                                                self.download_stop_event.set()
                                                self.log("🚨 [Auto Re-login] Could not re-authenticate after multiple attempts. Stopping workers cleanly.", tag="failed")

                                            self.needs_relogin = False

                                    time.sleep(1)
                                            
                                # Ensure threads are clean-joined
                                for t in worker_threads:
                                    try:
                                        t.join(timeout=1.0)
                                    except Exception:
                                        pass
                                if os.path.exists(storage_state_path):
                                    try:
                                        os.remove(storage_state_path)
                                    except Exception:
                                        pass
                                
                                if getattr(self, 'session_expired', False):
                                    self.log("⚠️ IFMIS Portal session expired or logged out. Cleaning up...", tag="failed")
                                    return

                                if self.download_stop_event.is_set():
                                    self.log("🛑 Download process stopped by user.", tag="failed")
                                    self._ui_completed_emitted = True
                                    def _enable_ui_stopped():
                                        self.btn_run.configure(state="normal", text="Start Download")
                                        if self.failed_ddos_list:
                                            self.btn_retry.configure(state="normal", text=f"Retry Failed ({len(self.failed_ddos_list)})")
                                        else:
                                            self.btn_retry.configure(state="disabled", text="Retry Failed (0)")
                                        self.btn_stop.setEnabled(False)
                                    self.after(0, _enable_ui_stopped)
                                else:
                                    self.log("\\n🎯 ALL PROCESSES COMPLETE FOR CURRENT QUEUE", tag="success")

                                    if self.failed_ddos_list:
                                        unique_failed = list(set(self.failed_ddos_list))
                                        self.log(f"⚠️ Warning: {len(unique_failed)} DDO(s) Failed.", tag="failed")
                                        self._ui_completed_emitted = True

                                        def _enable_ui_retry():
                                            self.failed_ddos_list = unique_failed
                                            self.btn_run.configure(state="normal", text="Start Download")
                                            self.btn_retry.configure(state="normal", text=f"Retry Failed ({len(self.failed_ddos_list)})")
                                            self.btn_stop.setEnabled(False)
                                        self.after(0, _enable_ui_retry)

                                        if getattr(self, "auto_retry_count", 0) < 1:
                                            self.auto_retry_count = getattr(self, "auto_retry_count", 0) + 1
                                            self.log("🔄 Automatically triggering 'Retry Failed' in 5 seconds...")
                                            self.current_action = "WAIT"
                                            self.after(5000, self.trigger_retry_phase)
                                            continue
                                        else:
                                            self.log("⚠️ Automatic retry limit reached. Use 'Retry Failed' manually if needed.", tag="warning")
                                    else:
                                        self.log("✨ 100% SUCCESS RATE! Task Completed.", tag="success")
                                        self._ui_completed_emitted = True
                                        def _enable_ui_success():
                                            self.failed_ddos_list = []
                                            self.btn_run.configure(state="normal", text="Start Download")
                                            self.btn_retry.configure(state="disabled", text="Retry Failed (0)")
                                            self.btn_stop.setEnabled(False)
                                        self.after(0, _enable_ui_success)
                        except Exception as phase3_error:
                            err_str = str(phase3_error).split('\n')[0][:80]
                            self.log(f"❌ Major Interruption: {err_str}", tag="failed")
                            
                            # Check if browser is closed/lost
                            browser_closed = self._is_browser_dead(browser, page)
                            if browser_closed:
                                self.log("⚠️ Browser session is dead or closed. Cleaning up...", tag="failed")
                                return
                            
                            self.log("🔄 Browser kept open. Re-enabling UI...")
                            self._ui_completed_emitted = True
                            def _enable_ui_fallback():
                                self.btn_run.configure(state="normal", text="Start Download")
                                if self.failed_ddos_list:
                                    self.btn_retry.configure(state="normal", text=f"Retry Failed ({len(self.failed_ddos_list)})")
                                self.btn_stop.setEnabled(False)
                            self.after(0, _enable_ui_fallback)
                            
                        # Keep session alive in WAIT with heartbeat unless browser died or IFMIS actually logged out
                        self.keep_browser_minimized_flag = False
                        browser_closed = self._is_browser_dead(browser, page)
                        session_expired = True
                        if not browser_closed:
                            try:
                                current_url = (page.url or "").lower()
                                has_login_box = page.locator("input[name='j_username']").count() > 0
                                if "ifms.htm" in current_url and "login" not in current_url and "logout" not in current_url and not has_login_box:
                                    session_expired = False
                            except Exception:
                                pass

                        if browser_closed or session_expired:
                            if browser_closed:
                                self.log("⚠️ Browser session is dead or closed. Cleaning up...", tag="failed")
                            else:
                                self.log("⚠️ IFMIS Portal logged out during download. Cleaning up...", tag="failed")
                            return

                        keep_alive = bool(getattr(self, "keep_alive", True))
                        if not keep_alive:
                            self.log("🚪 Heartbeat/Keep-Alive OFF — logging out safely after batch...", tag="info")
                            if sm:
                                try:
                                    sm.on_batch_finished(keep_alive=False, log_cb=lambda m, lvl="info": self.log(m, tag="success" if lvl == "success" else "normal"))
                                except Exception:
                                    pass
                            else:
                                self.safe_logout_session(page)
                            return

                        self.is_session_active = True
                        self.last_login_time = time.time()
                        self._persist_session_cookies(sm, context)
                        if sm:
                            try:
                                sm.on_batch_finished(keep_alive=True, log_cb=lambda m, lvl="info": self.log(m, tag="success" if lvl == "success" else "normal"))
                            except Exception:
                                pass
                        self.current_action = "WAIT"

        except Exception as e:
            self.log(f"❌ Fatal Playwright Initialization Error: {str(e)}", tag="failed")
        finally:
            self.is_session_active = False
            def _cleanup():
                self.stop_browser_monitor = True
                self.active_browser = None
                self.active_page = None
                if not getattr(self, '_ui_completed_emitted', False):
                    self.btn_run.configure(state="normal", text="Start Download")
                else:
                    self.btn_run.setEnabled(True)
                self.btn_fetch_ddo.configure(state="normal", text="Fetch DDO from IFMIS")
                self.btn_fetch_local_ddo.configure(state="normal")
                self.btn_treasury.configure(state="normal")
                self.entry_user.setEnabled(True)
                self.entry_pwd.setEnabled(True)
                self.fetch_overlay.hide()
            self.after(0, _cleanup)

    def download_worker_loop(self, task_queue, storage_state_path, thread_id, target_val):
        import queue
        import json
        import os
        import re
        import requests
        import ssl
        import urllib3
        import xml.etree.ElementTree as ET
        import pandas as pd
        import html
        from html.parser import HTMLParser

        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        # Legacy TLS adapter to bypass portal handshake failure
        class CustomTLSAdapter(requests.adapters.HTTPAdapter):
            def init_poolmanager(self, *args, **kwargs):
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                ctx.set_ciphers('DEFAULT:@SECLEVEL=1')
                if hasattr(ssl, 'OP_LEGACY_SERVER_CONNECT'):
                    ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
                kwargs['ssl_context'] = ctx
                return super().init_poolmanager(*args, **kwargs)

        # Dependency-free HTML table parser to extract report tables
        class HTMLTableParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tables = []
                self.current_table = []
                self.current_row = []
                self.current_cell = []
                self.in_cell = False

            def handle_starttag(self, tag, attrs):
                if tag in ('td', 'th'):
                    self.in_cell = True
                    self.current_cell = []
                elif tag == 'tr':
                    self.current_row = []
                elif tag == 'table':
                    self.current_table = []

            def handle_endtag(self, tag):
                if tag in ('td', 'th'):
                    self.in_cell = False
                    self.current_row.append(html.unescape(''.join(self.current_cell)).strip())
                elif tag == 'tr':
                    if hasattr(self, 'current_row') and self.current_row:
                        self.current_table.append(self.current_row)
                elif tag == 'table':
                    if hasattr(self, 'current_table') and self.current_table:
                        self.tables.append(self.current_table)

            def handle_data(self, data):
                if self.in_cell:
                    self.current_cell.append(data)

        self.log(f"[Thread {thread_id}] Worker started.")

        if not hasattr(self, 'global_ddo_cache_lock'):
            self.global_ddo_cache_lock = threading.Lock()
        if not hasattr(self, 'global_ddo_cache'):
            self.global_ddo_cache = {}

        s = requests.Session()
        s.mount('https://', CustomTLSAdapter())
        s.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/120.0.0.0'
        })

        # Track cookie generation so workers automatically sync when auto re-login refreshes cookies
        local_gen = getattr(self, "session_generation", 0)

        def _reload_worker_cookies(sess):
            with open(storage_state_path, "r", encoding="utf-8") as f:
                state = json.load(f)
            cookies = state.get("cookies", [])
            sess.cookies.clear()
            for c in cookies:
                sess.cookies.set(
                    c["name"],
                    c["value"],
                    domain=c.get("domain", "ifmisprod.mptreasury.gov.in"),
                    path=c.get("path", "/")
                )

        def _is_ifmis_response_expired(resp_obj):
            if resp_obj is None:
                return False
            r_url = (getattr(resp_obj, "url", "") or "").lower()
            txt = getattr(resp_obj, "text", "") or ""
            txt_low = txt.lower()
            return (
                "login" in r_url
                or "logout" in r_url
                or "session" in r_url
                or "getuseridforotp" in r_url
                or "j_username" in txt
                or "openloginwindow" in txt_low
                or "always make proper logout" in txt_low
                or "user is already logged" in txt_low
            )

        def _wait_and_refresh_session(req_gen):
            triggered_relogin = False
            with getattr(self, "relogin_lock", threading.Lock()):
                if getattr(self, "session_generation", 0) == req_gen:
                    if not getattr(self, "needs_relogin", False):
                        self.relogin_succeeded = False
                        self.needs_relogin = True
                        triggered_relogin = True

            if triggered_relogin:
                self.log(f"[Thread {thread_id}] Session expired on IFMS portal. Initiating auto re-authentication...", tag="warning")

            while getattr(self, "needs_relogin", False) and not self.abort_event.is_set() and not self.download_stop_event.is_set():
                time.sleep(0.5)

            if self.abort_event.is_set() or self.download_stop_event.is_set():
                return False, "Stopped during session recovery"

            if getattr(self, "session_generation", 0) <= req_gen and not getattr(self, "relogin_succeeded", False):
                return False, "Session expired and auto re-authentication failed"

            try:
                _reload_worker_cookies(s)
                self.log(f"[Thread {thread_id}] Cookies refreshed! Resuming {ddo_clean}...", tag="success")
            except Exception as refresh_err:
                self.log(f"[Thread {thread_id}] Warning refreshing cookies: {refresh_err}")
            return True, ""

        # Load session cookies from storage state
        cookies_loaded = False
        try:
            _reload_worker_cookies(s)
            cookies_loaded = True
        except Exception as e:
            self.log(f"[Thread {thread_id}] Fatal: Failed to load authenticated cookies: {str(e)}", tag="failed")
            self.download_stop_event.set()
            self.is_session_active = False
            self.session_expired = True
            return

        if not cookies_loaded:
            return

        # Thread-local DDO mappings cache: {tsry_code: ddo_cache_dict}
        thread_ddo_cache = {}

        while not self.abort_event.is_set() and not self.download_stop_event.is_set():
            # Block safely while paused by user
            while hasattr(self, 'pause_event') and not self.pause_event.is_set() and not self.abort_event.is_set() and not self.download_stop_event.is_set():
                time.sleep(0.5)

            if self.abort_event.is_set() or self.download_stop_event.is_set():
                break

            try:
                task = task_queue.get_nowait()
            except queue.Empty:
                break

            ddo_name = task["ddo_name"]
            seg_from = task["seg_from"]
            seg_to = task["seg_to"]
            month_year = task["month_year"]
            download_dir = task["download_dir"]
            success_path = task["success_path"]
            failed_path = task["failed_path"]
            clean_treasury = task["clean_treasury"]
            target_val = task.get("target_val", target_val)
            short_code = task.get("short_code", clean_treasury)

            parts = [p.strip() for p in re.split(r"\s*-\s*", ddo_name, 1)]
            ddo_clean = f"{parts[0]}-{parts[1]}" if len(parts) == 2 else ddo_name.strip()
            ddo_clean = re.sub(r'[\\/*?:"<>|]', "", ddo_clean)

            if task.get("is_excel"):
                expected_filename = os.path.join(download_dir, f"POL_{short_code}_{ddo_clean}_{month_year}.xlsx")
            else:
                expected_filename = os.path.join(download_dir, f"{short_code}_{ddo_clean}.xlsx")

            self.log(f"[Thread {thread_id}] Processing DDO: {ddo_clean}")

            # Thread-safe global DDO location mapping resolution
            parts_target = target_val.split("~")
            tsry_code = parts_target[0] if len(parts_target) >= 1 else target_val
            loc_code = parts_target[1] if len(parts_target) >= 2 else tsry_code

            with self.global_ddo_cache_lock:
                ddo_cache = self.global_ddo_cache.get(tsry_code)

            if not ddo_cache:
                fetched_cache = {}
                for ddo_fetch_try in range(2):
                    ddo_expired = False
                    for t_code in [tsry_code, loc_code]:
                        if not t_code:
                            continue
                        try:
                            cur_gen = getattr(self, "session_generation", 0)
                            if cur_gen != local_gen:
                                _reload_worker_cookies(s)
                                local_gen = cur_gen
                            ddo_url = f"https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getDDOListForSelectedTO&tsryLocationCode={t_code}"
                            headers_ddo = {
                                "Referer": "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-paymentOrderListForAG&elementId=10072358"
                            }
                            resp_ddo = s.post(ddo_url, data=f"ifms.htm?actionFlag=getDDOListForSelectedTO&tsryLocationCode={t_code}", headers=headers_ddo, timeout=45)
                            if resp_ddo.status_code == 200:
                                if _is_ifmis_response_expired(resp_ddo):
                                    ddo_expired = True
                                    ok_rec, _ = _wait_and_refresh_session(local_gen)
                                    local_gen = getattr(self, "session_generation", 0)
                                    if not ok_rec:
                                        break
                                    break
                                xml_nodes = re.findall(r'<ONE>(.*?)</ONE>', resp_ddo.text, re.DOTALL | re.IGNORECASE)
                                for text_val in xml_nodes:
                                    parts_xml = [p.strip() for p in text_val.split("~")]
                                    if len(parts_xml) >= 4:
                                        opt_val = f"{parts_xml[0]}-{parts_xml[1]}"
                                        opt_text = f"{parts_xml[2]}-{parts_xml[3]}"
                                        ddo_code_only = parts_xml[0].strip()
                                        fetched_cache[ddo_code_only] = opt_val
                                        fetched_cache[opt_text] = opt_val
                                if fetched_cache:
                                    break
                        except Exception:
                            pass
                    if fetched_cache or not ddo_expired or self.abort_event.is_set() or self.download_stop_event.is_set():
                        break
                
                with self.global_ddo_cache_lock:
                    if fetched_cache:
                        self.global_ddo_cache[tsry_code] = fetched_cache
                        ddo_cache = fetched_cache
                    else:
                        ddo_cache = self.global_ddo_cache.get(tsry_code, {})

            target_ddo_code = ddo_clean.split("-")[0].strip()

            ddo_val = None
            if ddo_cache and target_ddo_code in ddo_cache:
                ddo_val = ddo_cache[target_ddo_code]
            elif ddo_cache:
                for cache_text, cache_val in ddo_cache.items():
                    if cache_text.startswith(target_ddo_code) or target_ddo_code in cache_text:
                        ddo_val = cache_val
                        break

            # Fallback if IFMS DDO list does not contain code
            if not ddo_val:
                ddo_val = f"{target_ddo_code}-{target_ddo_code}"

            if not ddo_val:
                self.log(f"[Thread {thread_id}] Warning: DDO not found in treasury mapping: {ddo_clean}", tag="failed")
                with self.stats_lock:
                    self.failed_ddos_list.append(ddo_name)
                    now_str = datetime.now().strftime("%H:%M:%S")
                    with open(failed_path, "a", encoding="utf-8") as f:
                        f.write(f"[{now_str}] FAILED: {ddo_name} (Error: DDO not found in treasury mapping)\n")
                    self.global_failed_count += 1
                    self.after(0, lambda c=self.global_failed_count: self.lbl_failed.configure(text=f"Failed: {c}"))
                    
                    self.global_step_counter += 1
                    progress_val = self.global_step_counter / self.global_total_steps if self.global_total_steps > 0 else 1.0
                    self.after(0, lambda pv=progress_val: [self.progress_bar.set(pv), self.pct_label.configure(text=f"{int(pv * 100)}%")])
                task_queue.task_done()
                continue

            post_url = "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=getPaymentOrderListForAGData"
            headers = {
                "Referer": "https://ifmisprod.mptreasury.gov.in/IFMS/ifms.htm?actionFlag=rnd-paymentOrderListForAG&elementId=10072358",
                "Content-Type": "application/x-www-form-urlencoded"
            }
            # CTB Treasury Rule: If treasury is CTB (054 / CTB), force snaFlag to "0" (SNA)
            task_sna = task.get("sna_val")
            short_code_check = str(task.get("short_code", "")).upper()
            clean_tsry_check = str(task.get("clean_treasury", "")).upper()
            target_val_check = str(task.get("target_val", ""))
            
            if "CTB" in short_code_check or "CTB" in clean_tsry_check or "054" in target_val_check:
                task_sna = "0"
            elif not task_sna:
                task_sna = self.download_params.get("sna_val", "1")

            payload = {
                "fromDate": seg_from,
                "toDate": seg_to,
                "tsryList": target_val,
                "ddoCode": ddo_val,
                "snaFlag": task_sna
            }

            task_success = False
            task_skipped = False
            err_msg = ""
            import time

            max_attempts = 2
            attempt = 0
            reauth_retries = 0
            max_reauth_retries = 3
            while attempt < max_attempts:
                while hasattr(self, 'pause_event') and not self.pause_event.is_set() and not self.abort_event.is_set() and not self.download_stop_event.is_set():
                    time.sleep(0.2)

                while getattr(self, 'needs_relogin', False) and not self.abort_event.is_set() and not self.download_stop_event.is_set():
                    time.sleep(0.5)

                if self.abort_event.is_set() or self.download_stop_event.is_set():
                    break

                cur_gen = getattr(self, "session_generation", 0)
                if cur_gen != local_gen:
                    try:
                        _reload_worker_cookies(s)
                        local_gen = cur_gen
                    except Exception:
                        pass

                req_gen = local_gen
                try:
                    if attempt > 0:
                        self.log(f"[Thread {thread_id}] Retrying request for {ddo_clean} (Attempt {attempt + 1}/{max_attempts})...")
                    resp = s.post(post_url, data=payload, headers=headers, timeout=180)
                    if resp.status_code == 200:
                        html_content = resp.text
                        html_low = html_content.lower()

                        # Detect session expiration (synchronize auto re-login & retry cleanly in-place)
                        if _is_ifmis_response_expired(resp):
                            ok_rec, rec_err = _wait_and_refresh_session(req_gen)
                            local_gen = getattr(self, "session_generation", 0)
                            if not ok_rec:
                                err_msg = rec_err
                                break

                            reauth_retries += 1
                            if reauth_retries > max_reauth_retries:
                                err_msg = "Exceeded session recovery retry limit"
                                break
                            continue

                        # Detect no record found (retry to verify before declaring permanently skipped)
                        if any(k in html_content for k in ["No Record Found", "No records found", "No Record(s)? Found"]) or "no records found" in html_low:
                            if attempt < max_attempts - 1:
                                self.log(f"[Thread {thread_id}] 'No Record Found' returned for {ddo_clean} (Attempt {attempt + 1}/{max_attempts}). Retrying to verify...")
                                attempt += 1
                                time.sleep(2)
                                continue

                            self.log(f"[Thread {thread_id}] Verified: No records found for {ddo_clean}", tag="skipped")
                            with self.stats_lock:
                                now_str = datetime.now().strftime("%H:%M:%S")
                                if task.get("is_excel"):
                                    with open(success_path, "a", encoding="utf-8") as f:
                                        f.write(f"[{now_str}] SKIPPED: {os.path.basename(expected_filename)} (No Records Found)\n")
                                else:
                                    with open(success_path, "a", encoding="utf-8") as f:
                                        f.write(f"[{now_str}] SKIPPED: {ddo_name} (No Records Found.)\n")
                                self.global_skipped_count += 1
                                self.after(0, lambda c=self.global_skipped_count: self.lbl_skipped.configure(text=f"Skipped: {c}"))
                            task_skipped = True
                            task_success = True
                            break
                        else:
                            parser = HTMLTableParser()
                            parser.feed(html_content)
                            if parser.tables:
                                # Find the table containing report data headers
                                main_table = None
                                for table in parser.tables:
                                    if len(table) > 0:
                                        found_header = False
                                        for row in table[:3]:
                                            if any(k in cell.lower() for cell in row for k in ['party code', 'voucher number', 'amount paid', 'utr number', 'party name']):
                                                found_header = True
                                                break
                                        if found_header:
                                            main_table = table
                                            break
                                
                                if not main_table:
                                    # Fallback to largest table
                                    main_table = max(parser.tables, key=len)

                                if len(main_table) > 1:
                                    headers_row = main_table[0]
                                    data_rows = main_table[1:]
                                    # Handle case where some data rows have length mismatch
                                    max_cols = len(headers_row)
                                    padded_rows = []
                                    for r in data_rows:
                                        if len(r) < max_cols:
                                            r = r + [""] * (max_cols - len(r))
                                        elif len(r) > max_cols:
                                            r = r[:max_cols]
                                        padded_rows.append(r)
                                    
                                    df = pd.DataFrame(padded_rows, columns=headers_row)
                                    df.to_excel(expected_filename, index=False, engine='openpyxl')
                                    
                                    self.log(f"[Thread {thread_id}] Download completed: {os.path.basename(expected_filename)}", tag="success")
                                    with self.stats_lock:
                                        now_str = datetime.now().strftime("%H:%M:%S")
                                        if task.get("is_excel"):
                                            with open(success_path, "a", encoding="utf-8") as f:
                                                f.write(f"[{now_str}] SUCCESS: {os.path.basename(expected_filename)}\n")
                                        else:
                                            with open(success_path, "a", encoding="utf-8") as f:
                                                f.write(f"[{now_str}] SUCCESS: {ddo_name}\n")
                                        self.global_downloaded_count += 1
                                        self.after(0, lambda c=self.global_downloaded_count: self.lbl_downloaded.configure(text=f"Downloaded: {c}"))
                                    task_success = True
                                    break
                                else:
                                    raise Exception("Table is empty")
                            else:
                                raise Exception("No tables found in response HTML")
                    else:
                        raise Exception(f"HTTP Status {resp.status_code}")
                except requests.exceptions.Timeout as te:
                    err_msg = f"Read timed out (attempt {attempt + 1}/{max_attempts})"
                    self.log(f"[Thread {thread_id}] Warning: Request timed out for {ddo_clean} (Attempt {attempt + 1}).")
                    attempt += 1
                    if attempt < max_attempts:
                        time.sleep(3)
                except Exception as e:
                    err_msg = str(e).split('\n')[0][:80]
                    self.log(f"[Thread {thread_id}] Warning: Error for {ddo_clean} (Attempt {attempt + 1}): {err_msg}")
                    attempt += 1
                    if attempt < max_attempts:
                        time.sleep(3)

            if not task_success and not task_skipped:
                self.log(f"[Thread {thread_id}] Failed to download {ddo_clean}: {err_msg}", tag="failed")
                with self.stats_lock:
                    self.failed_ddos_list.append(ddo_name)
                    now_str = datetime.now().strftime("%H:%M:%S")
                    if task.get("is_excel"):
                        with open(failed_path, "a", encoding="utf-8") as f:
                            f.write(f"[{now_str}] FAILED: {os.path.basename(expected_filename)} (Error: {err_msg})\n")
                    else:
                        with open(failed_path, "a", encoding="utf-8") as f:
                            f.write(f"[{now_str}] FAILED: {ddo_name} (Error: {err_msg})\n")
                    self.global_failed_count += 1
                    self.after(0, lambda c=self.global_failed_count: self.lbl_failed.configure(text=f"Failed: {c}"))

            with self.stats_lock:
                self.global_step_counter += 1
                progress_val = self.global_step_counter / self.global_total_steps if self.global_total_steps > 0 else 1.0
                self.after(0, lambda pv=progress_val: [self.progress_bar.set(pv), self.pct_label.configure(text=f"{int(pv * 100)}%")])

            task_queue.task_done()

    def _populate_ddos(self, ddos):
        for cb in list(self.ddo_widgets.values()):
            self.checklist_layout.removeWidget(cb)
        
        self.ddo_checkboxes.clear()
        self.ddo_widgets.clear()
        self.live_ddos_list = ddos
        
        if hasattr(self, 'search_entry'):
            self.search_entry.delete(0, 'end')
            
        self.select_all_var.set(False)

        if self.empty_state_lbl:
            self.checklist_layout.removeWidget(self.empty_state_lbl)
            self.empty_state_lbl.deleteLater()
            self.empty_state_lbl = None

        for ddo in ddos:
            var = CompatibleBooleanVar(value=False)
            cb = CompatibleCheckBox(
                self.checklist_widget, 
                text=ddo, 
                variable=var,
                command=self.update_selected_count
            )
            cb.setStyleSheet(self.get_checkbox_style())
            self.checklist_layout.addWidget(cb)
            self.ddo_checkboxes[ddo] = var
            self.ddo_widgets[ddo] = cb
            
        self.update_selected_count()
        self.enable_download_ui()
        
        self.btn_fetch_ddo.configure(state="normal", text="Fetch DDO from IFMIS")
        self.btn_fetch_local_ddo.configure(state="normal")
        self.btn_treasury.configure(state="normal")

        try:
            self.raise_()
            self.activateWindow()
            self.showMaximized()
            
            try:
                from ctypes import windll
                hwnd = windll.user32.GetParent(self.winId())
                if hwnd:
                    windll.user32.ShowWindow(hwnd, 3) 
                    windll.user32.SetForegroundWindow(hwnd)
                else:
                    hwnd = self.winId()
                    windll.user32.ShowWindow(hwnd, 3)
                    windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
        except Exception as e:
            self.log(f"Warning: Could not maximize window automatically: {str(e)}", tag="failed")

    def trigger_download_phase(self, params=None):
        if params and isinstance(params, dict):
            self.download_params.update(params)

        is_excel = bool(self.download_params.get("is_excel") or (self.download_params.get("excel_tasks") and len(self.download_params.get("excel_tasks")) > 0))

        user = self.download_params.get("operator") or self.entry_user.get().strip()
        pwd = self.download_params.get("password") or self.entry_pwd.get().strip()

        if not user or not pwd:
            self.log("Error: Please enter Username and Password to start download.", tag="failed")
            return

        if not is_excel:
            selected_ddos = self.download_params.get("ddos") or [name for name, var in self.ddo_checkboxes.items() if var.get()]
            from_date = self.download_params.get("from_date") or self.entry_from.get()
            to_date = self.download_params.get("to_date") or self.entry_to.get()
            sna_val = self.download_params.get("sna_val") or ("1" if self.sna_dropdown.get() == "Non-SNA" else "0")
            
            if not all([from_date, to_date]):
                self.log("Error: Please fill both 'From' and 'To' dates.", tag="failed")
                return
            if not selected_ddos:
                self.log("Error: Select at least one DDO from the checklist.", tag="failed")
                return

            clean_treasury = self.download_params.get("clean_treasury") or self.current_treasury.split("-")[-1].replace(" Treasury", "").replace(" TREASURY", "").replace(" District", "").replace(" Office", "").strip()

            self.download_params.update({
                "ddos": selected_ddos,
                "from_date": from_date,
                "to_date": to_date,
                "sna_val": sna_val,
                "clean_treasury": clean_treasury,
                "treasury_name": self.download_params.get("treasury_name") or self.current_treasury,
                "is_retry": False
            })
        
        self.disable_all_ui()
        self.btn_run.configure(text="Downloading...")
        self.btn_stop.setEnabled(True)
        
        self.save_credentials()
        self.keep_browser_minimized_flag = False
        
        self.download_stop_event.clear()
        if not self.download_params.get("is_retry", False):
            self.auto_retry_count = 0
        try:
            session_age = time.time() - getattr(self, 'last_login_time', 0)
            br = getattr(self, 'active_browser', None)
            br_alive = bool(br and br.is_connected()) if br else False
        except Exception:
            session_age = 999999
            br_alive = False
        is_active = getattr(self, 'is_session_active', False) and br_alive and session_age <= 1800

        if is_active:
            self.log(f"⚡ Active IFMS browser session found ({int(session_age)}s old). Bypassing login phase and starting download...", tag="success")
            self.current_action = "DOWNLOAD"
            self.action_event.set()
        else:
            if getattr(self, 'is_session_active', False) and not br_alive:
                self.log("⚠️ Previous browser session closed. Initiating fresh login...", tag="warning")
            elif getattr(self, 'is_session_active', False) and session_age > 1800:
                self.log("⚠️ Active session expired. Initiating fresh login...", tag="warning")
            self.is_session_active = False
            self.abort_event.clear()
            self.action_event = threading.Event()
            self.action_event.clear()
            self.current_action = "DOWNLOAD"
            self.log("Launching browser for Login & Download...")
            self.start_browser_minimized_monitor()
            threading.Thread(target=self._playwright_state_machine, args=(user, pwd), daemon=True).start()



    def trigger_rerun_skipped_phase(self, params=None):
        if params and isinstance(params, dict):
            self.download_params.update(params)

        excel_download_dir = os.path.join(self.get_downloader_folder(), "POL")
        success_summary_path = os.path.join(excel_download_dir, "Success_Summary.txt")

        skipped_keys = set()
        skipped_count = 0
        success_lines = []
        if os.path.exists(success_summary_path):
            try:
                with open(success_summary_path, "r", encoding="utf-8") as rf:
                    for line in rf:
                        line_str = line.strip()
                        clean_line = re.sub(r"^\[\d{2}:\d{2}:\d{2}\]\s*", "", line_str).strip()
                        if clean_line.startswith("SKIPPED:"):
                            skipped_count += 1
                            fname = re.sub(r'\s*\((?:No Records Found|Error:).*?\)\s*$', '', clean_line[len("SKIPPED:"):].strip()).strip()
                            m_key = re.search(r'(\d{9,10}).*?_(\d{2}_\d{4})\.xlsx', fname)
                            if m_key:
                                skipped_keys.add((m_key.group(1), m_key.group(2)))
                            else:
                                skipped_keys.add(fname)
                        else:
                            success_lines.append(line + "\n" if not line.endswith("\n") else line)
            except Exception as e:
                self.log(f"Error reading summary file: {e}", tag="failed")

        if skipped_count == 0:
            self.log("No skipped files found in summary file to re-run.", tag="warning")
            return

        self.pending_clean_skipped = True
        self.log(f"Parsed {skipped_count} skipped record(s) for re-download (summary file will be updated after login).", tag="warning")

        # Filter input tasks to include ONLY the skipped items
        is_excel = bool(self.download_params.get("is_excel") or (self.download_params.get("excel_tasks") and len(self.download_params.get("excel_tasks")) > 0))

        if is_excel:
            original_tasks = self.download_params.get("excel_tasks", [])
            filtered_tasks = []
            for t in original_tasks:
                ddo_cd = str(t.get("DDO_CD", "")).strip()
                if ddo_cd.endswith(".0"): ddo_cd = ddo_cd[:-2]
                ddo_code = ddo_cd.split('-')[0].strip() if '-' in ddo_cd else ddo_cd
                try:
                    month_val = int(t.get("MONTH", 0))
                    year_val = int(t.get("YEAR", 0))
                    month_year = f"{month_val:02d}_{year_val}"
                except Exception:
                    month_year = f"{t.get('MONTH')}_{t.get('YEAR')}"
                
                if (ddo_code, month_year) in skipped_keys:
                    filtered_tasks.append(t)
            
            if filtered_tasks:
                self.log(f"Queue filtered: Reduced input from {len(original_tasks)} total rows -> {len(filtered_tasks)} skipped task(s).", tag="success")
                self.download_params["excel_tasks"] = filtered_tasks
                self.excel_tasks = filtered_tasks
            else:
                self.log(f"Note: Processing all {len(original_tasks)} tasks with summary checking.", tag="warning")
        else:
            original_ddos = self.download_params.get("ddos", [])
            filtered_ddos = []
            for ddo_str in original_ddos:
                code_only = ddo_str.split('-')[0].strip() if '-' in ddo_str else ddo_str.strip()
                if any(code_only == k[0] for k in skipped_keys if isinstance(k, tuple)):
                    filtered_ddos.append(ddo_str)
            
            if filtered_ddos:
                self.log(f"Queue filtered: Reduced DDO checklist from {len(original_ddos)} DDOs -> {len(filtered_ddos)} skipped DDO(s).", tag="success")
                self.download_params["ddos"] = filtered_ddos

        # Launch download phase with filtered skipped tasks
        self.trigger_download_phase(self.download_params)

    def trigger_retry_phase(self, params=None):
        if params and isinstance(params, dict):
            self.download_params.update(params)

        is_excel = bool(self.download_params.get("is_excel") or (self.download_params.get("excel_tasks") and len(self.download_params.get("excel_tasks")) > 0))

        user = self.download_params.get("operator") or self.entry_user.get().strip()
        pwd = self.download_params.get("password") or self.entry_pwd.get().strip()

        if not user or not pwd:
            self.log("Error: Please enter Username and Password to retry.", tag="failed")
            return

        if is_excel:
            excel_download_dir = os.path.join(self.get_downloader_folder(), "POL")
            failed_summary_path = os.path.join(excel_download_dir, "Failed_Summary.txt")

            failed_keys = set()
            failed_count = 0
            if os.path.exists(failed_summary_path):
                try:
                    with open(failed_summary_path, "r", encoding="utf-8") as rf:
                        for line in rf:
                            line_str = line.strip()
                            clean_line = re.sub(r"^\[\d{2}:\d{2}:\d{2}\]\s*", "", line_str).strip()
                            if clean_line and not clean_line.startswith("==="):
                                fname = re.sub(r'\s*\((?:No Records Found|Error:).*?\)\s*$', '', clean_line).strip()
                                if fname.startswith("FAILED:"):
                                    fname = fname[len("FAILED:"):].strip()
                                failed_count += 1
                                m_key = re.search(r'(\d{9,10}).*?_(\d{2}_\d{4})\.xlsx', fname)
                                if m_key:
                                    failed_keys.add((m_key.group(1), m_key.group(2)))
                                else:
                                    failed_keys.add(fname)
                except Exception as e:
                    self.log(f"Error reading failed summary file: {e}", tag="failed")

            if failed_count == 0:
                self.log("No failed files found in Failed_Summary.txt to retry.", tag="warning")
                return

            self.pending_clean_failed = True
            self.log(f"Parsed {failed_count} record(s) from Failed_Summary.txt for retry (summary file will be cleared after login).", tag="warning")

            original_tasks = self.download_params.get("excel_tasks", [])
            filtered_tasks = []
            for t in original_tasks:
                ddo_cd = str(t.get("DDO_CD", "")).strip()
                if ddo_cd.endswith(".0"): ddo_cd = ddo_cd[:-2]
                ddo_code = ddo_cd.split('-')[0].strip() if '-' in ddo_cd else ddo_cd
                try:
                    month_val = int(t.get("MONTH", 0))
                    year_val = int(t.get("YEAR", 0))
                    month_year = f"{month_val:02d}_{year_val}"
                except Exception:
                    month_year = f"{t.get('MONTH')}_{t.get('YEAR')}"

                if (ddo_code, month_year) in failed_keys:
                    filtered_tasks.append(t)

            if filtered_tasks:
                self.log(f"Queue filtered for Retry: Reduced input from {len(original_tasks)} total rows -> {len(filtered_tasks)} failed task(s).", tag="success")
                self.download_params["excel_tasks"] = filtered_tasks
                self.excel_tasks = filtered_tasks
            else:
                self.log(f"Note: Could not match exact failed keys. Processing all {len(original_tasks)} tasks.", tag="warning")

            self.trigger_download_phase(self.download_params)

        else:
            from_date = self.download_params.get("from_date") or self.entry_from.get().strip()
            to_date = self.download_params.get("to_date") or self.entry_to.get().strip()
            treasury_name = self.download_params.get("treasury_name") or self.current_treasury

            if not from_date or not to_date:
                self.log("Error: Please fill both From and To dates to load failures.", tag="failed")
                return

            date_segments = split_date_range_by_months(from_date, to_date)
            clean_treasury = treasury_name.split("-")[-1].replace(" Treasury", "").replace(" TREASURY", "").replace(" District", "").replace(" Office", "").strip()
            short_code = treasury_name.split("-")[1].strip()

            failed_combinations = set()
            failed_ddos_set = set()

            for seg_from, seg_to in date_segments:
                try:
                    d, m, y = seg_from.split('/')
                    month_year = f"{m}_{y}"
                except ValueError:
                    month_year = seg_from.replace('/', '_')

                user_data_dir = self.get_downloader_folder()
                download_dir = os.path.join(user_data_dir, f"POL_{short_code}_{month_year}")
                failed_path = os.path.join(download_dir, f"Failed_Summary_{short_code}_{month_year}.txt")

                if os.path.exists(failed_path):
                    with open(failed_path, "r", encoding="utf-8") as f:
                        for line in f:
                            line_str = line.strip()
                            clean_line = re.sub(r"^\[\d{2}:\d{2}:\d{2}\]\s*", "", line_str).strip()
                            if clean_line and not clean_line.startswith("==="):
                                ddo = clean_line
                                if ddo.startswith("FAILED:"):
                                    ddo = ddo[len("FAILED:"):].split(" (")[0].strip()
                                else:
                                    ddo = ddo.split(" (")[0].strip()
                                if ddo:
                                    failed_combinations.add((ddo, month_year))
                                    failed_ddos_set.add(ddo)

            failed_ddos_from_file = sorted(list(failed_ddos_set))

            if not failed_ddos_from_file:
                self.log("Warning: No failed DDOs found in Failed_Summary logs for these dates.", tag="failed")
                return

            self.log(f"Retrying {len(failed_ddos_from_file)} Unique Failed DDOs across segment(s)...")

            self.select_all_var.set(False)
            for ddo, var in self.ddo_checkboxes.items():
                if ddo in failed_ddos_from_file:
                    var.set(True)
                else:
                    var.set(False)
            self.update_selected_count()

            self.download_params.update({
                "ddos": failed_ddos_from_file,
                "from_date": from_date,
                "to_date": to_date,
                "sna_val": self.download_params.get("sna_val") or ("1" if self.sna_dropdown.get() == "Non-SNA" else "0"),
                "clean_treasury": clean_treasury,
                "treasury_name": treasury_name,
                "is_retry": True,
                "failed_combinations": failed_combinations
            })

            self.trigger_download_phase(self.download_params)

    def trigger_stop_download(self):
        self.log("Stopping active downloading process...", tag="failed")
        self.download_stop_event.set()
        self.safe_logout_session()
        self.btn_stop.setEnabled(False)

    def get_checkbox_style(self):
        is_dark = getattr(self, 'is_dark_mode', True)
        if is_dark:
            return """
                QCheckBox {
                    color: white;
                    spacing: 8px;
                    font-size: 13px;
                }
                QCheckBox::indicator {
                    width: 18px;
                    height: 18px;
                    border: 1px solid #5DA9E9;
                    border-radius: 3px;
                    background-color: #121214;
                }
                QCheckBox::indicator:checked {
                    background-color: #5DA9E9;
                }
            """
        else:
            return """
                QCheckBox {
                    color: #1a1a2e;
                    spacing: 8px;
                    font-size: 13px;
                }
                QCheckBox::indicator {
                    width: 18px;
                    height: 18px;
                    border: 1px solid #1976d2;
                    border-radius: 3px;
                    background-color: #ffffff;
                }
                QCheckBox::indicator:checked {
                    background-color: #1976d2;
                }
            """

    def apply_theme(self, is_dark):
        self.is_dark_mode = is_dark
        # Background is governed by the global QSS_STYLESHEET
        # We enforce pointing hand cursors on checkboxes and pushbuttons dynamically
        for btn in self.findChildren(QPushButton):
            btn.setCursor(Qt.PointingHandCursor)
        for cb in self.findChildren(QCheckBox):
            cb.setCursor(Qt.PointingHandCursor)
        for combobox in self.findChildren(QComboBox):
            combobox.setCursor(Qt.PointingHandCursor)

    def setup_network_logging(self, page, name="headed"):
        def log_request(req):
            try:
                url = req.url
                if "mptreasury.gov.in" in url.lower():
                    log_file = os.path.join(self.get_downloader_folder(), "network_log.txt")
                    with open(log_file, "a", encoding="utf-8") as lf:
                        lf.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{name}] REQUEST: {req.method} -> {url}\n")
                        if req.headers:
                            lf.write("Headers:\n")
                            for k, v in req.headers.items():
                                if k.lower() in ["content-type", "referer", "origin"]:
                                    lf.write(f"  {k}: {v}\n")
                        if req.post_data:
                            lf.write(f"Post Data: {req.post_data}\n")
            except Exception:
                pass

        def log_response(res):
            try:
                url = res.url
                if "mptreasury.gov.in" in url.lower():
                    log_file = os.path.join(self.get_downloader_folder(), "network_log.txt")
                    with open(log_file, "a", encoding="utf-8") as lf:
                        lf.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{name}] RESPONSE {res.status} <- {url}\n")
                        if res.headers:
                            lf.write("Response Headers:\n")
                            for k, v in res.headers.items():
                                if k.lower() in ["content-type", "location", "set-cookie"]:
                                    lf.write(f"  {k}: {v}\n")
                        try:
                            ct = res.headers.get("content-type", "").lower()
                            if "text" in ct or "html" in ct or "json" in ct:
                                text = res.text()
                                if text:
                                    lf.write(f"Response Preview: {text[:300]}...\n")
                        except Exception:
                            pass
            except Exception:
                pass

        page.on("request", log_request)
        page.on("response", log_response)

    def get_downloader_folder(self):
        try:
            from services.common import resolve_user_treasury_dir
            return resolve_user_treasury_dir(create=False)
        except Exception:
            pass
        try:
            from services.common import resolve_storage_root
            return resolve_storage_root()
        except Exception:
            return os.path.join(get_real_desktop(), "TI Studio")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#121214"))
    palette.setColor(QPalette.WindowText, QColor("white"))
    palette.setColor(QPalette.Base, QColor("#1A1A1D"))
    palette.setColor(QPalette.AlternateBase, QColor("#2B2B30"))
    palette.setColor(QPalette.ToolTipBase, QColor("white"))
    palette.setColor(QPalette.ToolTipText, QColor("white"))
    palette.setColor(QPalette.Text, QColor("white"))
    palette.setColor(QPalette.Button, QColor("#2B2B30"))
    palette.setColor(QPalette.ButtonText, QColor("white"))
    palette.setColor(QPalette.BrightText, Qt.red)
    palette.setColor(QPalette.Link, QColor("#3498DB"))
    palette.setColor(QPalette.Highlight, QColor("#3498DB"))
    palette.setColor(QPalette.HighlightedText, Qt.black)
    app.setPalette(palette)
    
    gui = ReportAutomationGUI()
    gui.show()
    sys.exit(app.exec())
