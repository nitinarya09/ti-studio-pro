# -*- coding: utf-8 -*-
import os
import pandas as pd
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
                                QFrame, QScrollArea, QSizePolicy)
from PySide6.QtCore import Qt, QMargins
from PySide6.QtGui import QBrush, QColor, QFont, QPainter
from PySide6.QtCharts import (QChart, QChartView, QPieSeries, QBarSeries, 
                              QBarSet, QBarCategoryAxis, QValueAxis, QLineSeries)

import merge_logic

class DashboardWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        # Scroll Area for responsive sizing
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { border: none; background-color: #0f1013; }")
        
        self.container = QWidget()
        self.container.setStyleSheet("QWidget { background-color: #0f1013; }")
        self.container_layout = QVBoxLayout(self.container)
        self.container_layout.setContentsMargins(30, 25, 30, 25)
        self.container_layout.setSpacing(20)
        
        self.scroll.setWidget(self.container)
        self.layout.addWidget(self.scroll)

        # 1. Header Section
        self.setup_header()

        # 2. KPI Section
        self.setup_kpis()

        # 3. Charts Grid Section
        self.setup_charts_grid()

        # Placeholder label when no data is loaded
        self.no_data_label = QLabel("No merged database loaded. Please select files and load the database first.")
        self.no_data_label.setStyleSheet("color: #9ea3ad; font-size: 14px;")
        self.no_data_label.setAlignment(Qt.AlignCenter)
        self.container_layout.addWidget(self.no_data_label)
        self.no_data_label.hide()

    def setup_header(self):
        header_widget = QWidget()
        h_layout = QVBoxLayout(header_widget)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(4)
        
        title = QLabel("TI Studio Pro: Executive Dashboard")
        title.setStyleSheet("color: #ffffff; font-size: 22px; font-weight: bold;")
        h_layout.addWidget(title)
        
        subtitle = QLabel("Interactive data visualization and visual audit breakdown")
        subtitle.setStyleSheet("color: #9ea3ad; font-size: 13px;")
        h_layout.addWidget(subtitle)
        
        self.container_layout.addWidget(header_widget)

    def setup_kpis(self):
        self.kpi_widget = QWidget()
        self.kpi_layout = QHBoxLayout(self.kpi_widget)
        self.kpi_layout.setContentsMargins(0, 0, 0, 0)
        self.kpi_layout.setSpacing(15)
        
        self.card_amount = self.create_kpi_card("TOTAL DISBURSED AMOUNT", "₹0.00")
        self.card_tx = self.create_kpi_card("TOTAL TRANSACTIONS", "0")
        self.card_accounts = self.create_kpi_card("UNIQUE ACCOUNTS AUDITED", "0")
        self.card_ddos = self.create_kpi_card("UNIQUE DDO SOURCES", "0")
        
        self.kpi_layout.addWidget(self.card_amount)
        self.kpi_layout.addWidget(self.card_tx)
        self.kpi_layout.addWidget(self.card_accounts)
        self.kpi_layout.addWidget(self.card_ddos)
        
        self.container_layout.addWidget(self.kpi_widget)

    def create_kpi_card(self, title, value) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet("""
            QFrame#card {
                background-color: #1e2127;
                border: 1px solid #2d3139;
                border-radius: 8px;
            }
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(6)
        
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet("color: #9ea3ad; font-size: 10px; font-weight: bold; letter-spacing: 0.5px;")
        
        val_lbl = QLabel(value)
        val_lbl.setStyleSheet("color: #ffffff; font-size: 20px; font-weight: bold;")
        
        layout.addWidget(title_lbl)
        layout.addWidget(val_lbl)
        
        # Store label references so they can be updated dynamically
        card.val_lbl = val_lbl
        return card

    def setup_charts_grid(self):
        self.charts_widget = QWidget()
        self.charts_layout = QVBoxLayout(self.charts_widget)
        self.charts_layout.setContentsMargins(0, 0, 0, 0)
        self.charts_layout.setSpacing(20)
        
        # Row 1: Bar Chart (Top DDOs) & Pie Chart (Bill Types)
        row1 = QWidget()
        row1_layout = QHBoxLayout(row1)
        row1_layout.setContentsMargins(0, 0, 0, 0)
        row1_layout.setSpacing(15)
        
        self.bar_view = QChartView()
        self.bar_view.setObjectName("card")
        self.bar_view.setRenderHint(QPainter.Antialiasing)
        self.bar_view.setStyleSheet("QFrame#card { background-color: #1e2127; border: 1px solid #2d3139; border-radius: 8px; }")
        self.bar_view.setMinimumHeight(350)
        
        self.pie_view = QChartView()
        self.pie_view.setObjectName("card")
        self.pie_view.setRenderHint(QPainter.Antialiasing)
        self.pie_view.setStyleSheet("QFrame#card { background-color: #1e2127; border: 1px solid #2d3139; border-radius: 8px; }")
        self.pie_view.setMinimumHeight(350)
        
        row1_layout.addWidget(self.bar_view, stretch=1)
        row1_layout.addWidget(self.pie_view, stretch=1)
        
        # Row 2: Line Chart (Timeline Trend)
        self.line_view = QChartView()
        self.line_view.setObjectName("card")
        self.line_view.setRenderHint(QPainter.Antialiasing)
        self.line_view.setStyleSheet("QFrame#card { background-color: #1e2127; border: 1px solid #2d3139; border-radius: 8px; }")
        self.line_view.setMinimumHeight(320)
        
        self.charts_layout.addWidget(row1)
        self.charts_layout.addWidget(self.line_view)
        
        self.container_layout.addWidget(self.charts_widget)

    def load_data(self):
        """Loads and visualizes the database data."""
        df = merge_logic.get_cached_df(merge_logic.DB_NAME, merge_logic.TABLE_NAME)
        if df is None or df.empty:
            self.kpi_widget.hide()
            self.charts_widget.hide()
            self.no_data_label.show()
            return

        self.no_data_label.hide()
        self.kpi_widget.show()
        self.charts_widget.show()

        # Resolve columns dynamically
        norm = {c.lower().replace(" ", "_").replace(".", ""): c for c in df.columns}
        
        acc_col = next((norm[c] for c in ["account_number","accountnumber","account_no","acc_no"] if c in norm), None)
        amt_col = next((norm[c] for c in ["amount_paid","amountpaid","amount","amt_paid"] if c in norm), None)
        bt_col = next((norm[c] for c in ["bill_type","billtype","bill_category"] if c in norm), None)
        party_col = next((norm[c] for c in ["party_name","partyname","beneficiary_name","name"] if c in norm), None)
        date_col = next((norm[c] for c in ["date_of_payment","dateofpayment","payment_date","date"] if c in norm), None)
        source_col = next((norm[c] for c in ["source_file","sourcefile","source"] if c in norm), "Source_File")

        # 1. Update KPI Card Labels
        total_amount = df[amt_col].sum() if amt_col else 0.0
        self.card_amount.val_lbl.setText(f"₹{merge_logic.format_indian_currency(total_amount)}")
        self.card_tx.val_lbl.setText(f"{len(df):,}")
        
        acc_count = df[acc_col].nunique() if acc_col else 0
        self.card_accounts.val_lbl.setText(f"{acc_count:,}")
        
        ddo_count = df[source_col].nunique() if source_col in df.columns else 1
        self.card_ddos.val_lbl.setText(f"{ddo_count:,}")

        # 2. Render Top 5 DDOs / Source Files (Bar Chart)
        self.render_bar_chart(df, source_col, amt_col)

        # 3. Render Bill Type Distribution (Pie Chart)
        self.render_pie_chart(df, bt_col, amt_col)

        # 4. Render Daily/Monthly Trend (Line Chart)
        self.render_line_chart(df, date_col, amt_col)

    def render_bar_chart(self, df, source_col, amt_col):
        chart = QChart()
        chart.setTitle("Top 5 DDO Sources by Amount (₹)")
        chart.setTheme(QChart.ChartThemeDark)
        chart.setBackgroundBrush(QBrush(QColor("#1e2127")))
        chart.setMargins(QMargins(15, 15, 15, 15))

        if source_col in df.columns and amt_col:
            # Group by and take top 5
            grp = df.groupby(source_col)[amt_col].sum().sort_values(ascending=False).head(5)
            categories = [os.path.basename(str(x))[:20] for x in grp.index]
            values = list(grp.values)
            
            bar_set = QBarSet("Disbursed Amount")
            bar_set.setColor(QColor("#2ca0df"))
            for v in values:
                bar_set.append(v)
                
            series = QBarSeries()
            series.append(bar_set)
            chart.addSeries(series)

            axis_x = QBarCategoryAxis()
            axis_x.append(categories)
            chart.addAxis(axis_x, Qt.AlignBottom)
            series.attachAxis(axis_x)

            axis_y = QValueAxis()
            axis_y.setLabelFormat("₹%.0f")
            chart.addAxis(axis_y, Qt.AlignLeft)
            series.attachAxis(axis_y)
        
        self.bar_view.setChart(chart)

    def render_pie_chart(self, df, bt_col, amt_col):
        chart = QChart()
        chart.setTitle("Audit Breakdown by Bill Type")
        chart.setTheme(QChart.ChartThemeDark)
        chart.setBackgroundBrush(QBrush(QColor("#1e2127")))
        chart.setMargins(QMargins(15, 15, 15, 15))

        if bt_col and amt_col:
            grp = df.groupby(bt_col)[amt_col].sum().sort_values(ascending=False)
            top_4 = grp.head(4)
            others_sum = grp.iloc[4:].sum() if len(grp) > 4 else 0.0
            
            series = QPieSeries()
            for label, val in top_4.items():
                series.append(str(label), val)
            if others_sum > 0:
                series.append("Others", others_sum)
                
            for slice_item in series.slices():
                slice_item.setLabelVisible(True)
                percentage = 100 * slice_item.percentage()
                slice_item.setLabel(f"{slice_item.label()} ({percentage:.1f}%)")
                
            chart.addSeries(series)
            
        self.pie_view.setChart(chart)

    def render_line_chart(self, df, date_col, amt_col):
        chart = QChart()
        chart.setTitle("Payment Timeline Trend")
        chart.setTheme(QChart.ChartThemeDark)
        chart.setBackgroundBrush(QBrush(QColor("#1e2127")))
        chart.setMargins(QMargins(15, 15, 15, 15))

        if date_col and amt_col:
            df_temp = df[[date_col, amt_col]].copy()
            df_temp["_date"] = pd.to_datetime(df_temp[date_col], dayfirst=True, errors="coerce")
            df_temp = df_temp.dropna(subset=["_date"])
            
            if not df_temp.empty:
                trend = df_temp.groupby("_date")[amt_col].sum().sort_index()
                
                series = QLineSeries()
                series.setColor(QColor("#e8c84a"))
                
                categories = []
                for idx, (dt, val) in enumerate(trend.items()):
                    series.append(idx, val)
                    categories.append(dt.strftime("%d-%b"))
                
                chart.addSeries(series)
                
                axis_x = QBarCategoryAxis()
                stride = max(1, len(categories) // 10)
                sparse_categories = [categories[i] if i % stride == 0 else "" for i in range(len(categories))]
                axis_x.append(sparse_categories)
                chart.addAxis(axis_x, Qt.AlignBottom)
                series.attachAxis(axis_x)

                axis_y = QValueAxis()
                axis_y.setLabelFormat("₹%.0f")
                chart.addAxis(axis_y, Qt.AlignLeft)
                series.attachAxis(axis_y)
        
        self.line_view.setChart(chart)
