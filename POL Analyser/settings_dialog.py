# -*- coding: utf-8 -*-
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, 
                                QPushButton, QFormLayout, QSpinBox, QSlider, 
                                QLineEdit, QCheckBox, QScrollArea, QWidget)
from PySide6.QtCore import Qt
import settings_manager

class FlagSettingsDialog(QDialog):
    def __init__(self, flag_num, parent=None):
        super().__init__(parent)
        self.flag_num = flag_num
        self.flag_key = f"flag_{flag_num}"
        self.setWindowTitle(f"Flag {flag_num} Settings Configuration")
        self.resize(450, 320)
        self.setStyleSheet("""
            QDialog {
                background-color: #17191d;
                color: #f0f0f0;
            }
            QLabel {
                color: #f0f0f0;
                font-size: 12px;
            }
            QLineEdit {
                background-color: #1e2127;
                border: 1px solid #4b4f57;
                border-radius: 4px;
                padding: 4px;
                color: white;
            }
            QSpinBox {
                background-color: #1e2127;
                border: 1px solid #4b4f57;
                border-radius: 4px;
                padding: 4px;
                color: white;
            }
            QPushButton {
                font-weight: bold;
                padding: 6px 12px;
                border-radius: 4px;
            }
        """)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(20, 20, 20, 20)
        self.layout.setSpacing(15)

        self.info_lbl = QLabel(f"Modify thresholds/parameters for Flag {flag_num} to run analysis with custom settings in real-time.")
        self.info_lbl.setWordWrap(True)
        self.info_lbl.setStyleSheet("color: #9ea3ad; font-size: 11px;")
        self.layout.addWidget(self.info_lbl)

        # Form layout container
        self.form_widget = QWidget()
        self.form_layout = QFormLayout(self.form_widget)
        self.form_layout.setSpacing(10)
        self.layout.addWidget(self.form_widget)

        self.inputs = {}
        self.build_inputs()

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setStyleSheet("background-color: #2d3139; color: white;")
        self.cancel_btn.clicked.connect(self.reject)
        
        self.save_btn = QPushButton("Save & Apply")
        self.save_btn.setStyleSheet("background-color: #2ca0df; color: white;")
        self.save_btn.clicked.connect(self.save_and_apply)
        
        btn_layout.addWidget(self.cancel_btn)
        btn_layout.addWidget(self.save_btn)
        self.layout.addLayout(btn_layout)

    def build_inputs(self):
        # Dynamically build based on flag number
        if self.flag_num in (1, 10):
            val = settings_manager.get_setting(self.flag_key, "similarity_threshold", 0.85)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(50, 100)
            slider.setValue(int(val * 100))
            
            lbl_val = QLabel(f"{val:.2f}")
            slider.valueChanged.connect(lambda v: lbl_val.setText(f"{v/100:.2f}"))
            
            row = QHBoxLayout()
            row.addWidget(slider)
            row.addWidget(lbl_val)
            
            self.form_layout.addRow("Name Similarity Threshold:", row)
            self.inputs["similarity_threshold"] = (slider, "slider")

        elif self.flag_num in (2, 14, 18):
            val = settings_manager.get_setting(self.flag_key, "min_party_codes", 2)
            sb = QSpinBox()
            sb.setRange(2, 50)
            sb.setValue(val)
            self.form_layout.addRow("Min Party Codes per Account:", sb)
            self.inputs["min_party_codes"] = (sb, "spinbox")

            val_filter = settings_manager.get_setting(self.flag_key, "filter_same_beneficiary", False)
            cb = QCheckBox("Filter same beneficiary (suppress clerical re-registrations)")
            cb.setChecked(bool(val_filter))
            self.form_layout.addRow("Clerical Filter:", cb)
            self.inputs["filter_same_beneficiary"] = (cb, "checkbox")

        elif self.flag_num == 3:
            val = settings_manager.get_setting(self.flag_key, "min_payments")
            sb = QSpinBox()
            sb.setRange(2, 100)
            sb.setValue(val)
            self.form_layout.addRow("Min Payments per Account:", sb)
            self.inputs["min_payments"] = (sb, "spinbox")

        elif self.flag_num in (4, 17):
            val = settings_manager.get_setting(self.flag_key, "min_amount")
            le = QLineEdit(str(val))
            self.form_layout.addRow("Min Amount Threshold (₹):", le)
            self.inputs["min_amount"] = (le, "float")

        elif self.flag_num == 5:
            val_pay = settings_manager.get_setting(self.flag_key, "min_pay_bill")
            val_fvc = settings_manager.get_setting(self.flag_key, "min_fvc_bill")
            le_pay = QLineEdit(str(val_pay))
            le_fvc = QLineEdit(str(val_fvc))
            self.form_layout.addRow("Min Pay Bill Amount (₹):", le_pay)
            self.form_layout.addRow("Min FVC Bill Amount (₹):", le_fvc)
            self.inputs["min_pay_bill"] = (le_pay, "float")
            self.inputs["min_fvc_bill"] = (le_fvc, "float")

        elif self.flag_num == 6:
            val_pay = settings_manager.get_setting(self.flag_key, "min_pay_bill")
            val_gs = settings_manager.get_setting(self.flag_key, "min_grant_scholarship")
            le_pay = QLineEdit(str(val_pay))
            le_gs = QLineEdit(str(val_gs))
            self.form_layout.addRow("Min Pay Bill Amount (₹):", le_pay)
            self.form_layout.addRow("Min Grant/Scholarship Amount (₹):", le_gs)
            self.inputs["min_pay_bill"] = (le_pay, "float")
            self.inputs["min_grant_scholarship"] = (le_gs, "float")

        elif self.flag_num == 7:
            val_pen = settings_manager.get_setting(self.flag_key, "min_pension")
            val_sch = settings_manager.get_setting(self.flag_key, "min_scholarship")
            le_pen = QLineEdit(str(val_pen))
            le_sch = QLineEdit(str(val_sch))
            self.form_layout.addRow("Min Pension Amount (₹):", le_pen)
            self.form_layout.addRow("Min Scholarship Amount (₹):", le_sch)
            self.inputs["min_pension"] = (le_pen, "float")
            self.inputs["min_scholarship"] = (le_sch, "float")

        elif self.flag_num == 8:
            val_pen = settings_manager.get_setting(self.flag_key, "min_pension")
            val_fvc = settings_manager.get_setting(self.flag_key, "min_fvc")
            le_pen = QLineEdit(str(val_pen))
            le_fvc = QLineEdit(str(val_fvc))
            self.form_layout.addRow("Min Pension Amount (₹):", le_pen)
            self.form_layout.addRow("Min FVC Amount (₹):", le_fvc)
            self.inputs["min_pension"] = (le_pen, "float")
            self.inputs["min_fvc"] = (le_fvc, "float")

        elif self.flag_num == 9:
            val = settings_manager.get_setting(self.flag_key, "min_gpf_bills")
            sb = QSpinBox()
            sb.setRange(2, 50)
            sb.setValue(val)
            self.form_layout.addRow("Min DPF/GPF Bills per Account:", sb)
            self.inputs["min_gpf_bills"] = (sb, "spinbox")

        elif self.flag_num == 10:
            val = settings_manager.get_setting(self.flag_key, "target_types")
            # Build scrollable list of checkboxes for target types
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFixedHeight(120)
            scroll_content = QWidget()
            scroll_layout = QVBoxLayout(scroll_content)
            scroll_layout.setSpacing(4)
            
            all_types = ["Pay Bill", "TA Bill", "FVC Bill", "Scholarship", "Grant", "Pension", "Medical", "Refund", "Arrear", "DPF/GPF", "RefundGST", "WorkID", "CVP Bill", "DCRG Bill"]
            self.checkboxes = {}
            for t in all_types:
                cb = QCheckBox(t)
                cb.setChecked(t in val)
                scroll_layout.addWidget(cb)
                self.checkboxes[t] = cb
                
            scroll.setWidget(scroll_content)
            self.form_layout.addRow("Select Target Bill Categories:", scroll)
            self.inputs["target_types"] = (self.checkboxes, "checkboxes")

        elif self.flag_num == 11:
            val = settings_manager.get_setting(self.flag_key, "ranges")
            le = QLineEdit(str(val))
            self.form_layout.addRow("Suspicious Ranges (comma-separated):", le)
            self.inputs["ranges"] = (le, "text")

        elif self.flag_num == 12:
            val_amt = settings_manager.get_setting(self.flag_key, "ta_amount")
            val_cnt = settings_manager.get_setting(self.flag_key, "max_ta_bills")
            le_amt = QLineEdit(str(val_amt))
            sb_cnt = QSpinBox()
            sb_cnt.setRange(2, 50)
            sb_cnt.setValue(val_cnt)
            self.form_layout.addRow("High Value TA Amount (₹):", le_amt)
            self.form_layout.addRow("Max Allowed TA Bills (Frequency):", sb_cnt)
            self.inputs["ta_amount"] = (le_amt, "float")
            self.inputs["max_ta_bills"] = (sb_cnt, "spinbox")

        elif self.flag_num == 13:
            val = settings_manager.get_setting(self.flag_key, "yearly_sum")
            le = QLineEdit(str(val))
            self.form_layout.addRow("Yearly Sum Threshold (₹):", le)
            self.inputs["yearly_sum"] = (le, "float")

        elif self.flag_num == 15:
            val = settings_manager.get_setting(self.flag_key, "min_pay_bills")
            sb = QSpinBox()
            sb.setRange(2, 100)
            sb.setValue(val)
            self.form_layout.addRow("Min Payments per Account:", sb)
            self.inputs["min_pay_bills"] = (sb, "spinbox")

        elif self.flag_num == 16:
            val_high = settings_manager.get_setting(self.flag_key, "high_amount")
            val_cnt = settings_manager.get_setting(self.flag_key, "suspicious_count")
            val_susp = settings_manager.get_setting(self.flag_key, "suspicious_amount")
            
            le_high = QLineEdit(str(val_high))
            sb_cnt = QSpinBox()
            sb_cnt.setRange(2, 50)
            sb_cnt.setValue(val_cnt)
            le_susp = QLineEdit(str(val_susp))
            
            self.form_layout.addRow("High Value Pay Bill Amount (₹):", le_high)
            self.form_layout.addRow("Suspicious Count (Frequency):", sb_cnt)
            self.form_layout.addRow("Suspicious Amount Threshold (₹):", le_susp)
            
            self.inputs["high_amount"] = (le_high, "float")
            self.inputs["suspicious_count"] = (sb_cnt, "spinbox")
            self.inputs["suspicious_amount"] = (le_susp, "float")

        elif self.flag_num == 19:
            val = settings_manager.get_setting(self.flag_key, "min_ddos")
            sb = QSpinBox()
            sb.setRange(2, 50)
            sb.setValue(val)
            self.form_layout.addRow("Min DDO Sources per Account/Name:", sb)
            self.inputs["min_ddos"] = (sb, "spinbox")

    def save_and_apply(self):
        for key, (widget, itype) in self.inputs.items():
            if itype == "slider":
                val = widget.value() / 100.0
                settings_manager.set_setting(self.flag_key, key, val)
            elif itype == "spinbox":
                val = widget.value()
                settings_manager.set_setting(self.flag_key, key, val)
            elif itype == "float":
                try:
                    val = float(widget.text())
                    settings_manager.set_setting(self.flag_key, key, val)
                except ValueError:
                    pass
            elif itype == "text":
                val = widget.text().strip()
                settings_manager.set_setting(self.flag_key, key, val)
            elif itype == "checkbox":
                settings_manager.set_setting(self.flag_key, key, widget.isChecked())
            elif itype == "checkboxes":
                checked = [k for k, cb in widget.items() if cb.isChecked()]
                settings_manager.set_setting(self.flag_key, key, checked)
                
        self.accept()
