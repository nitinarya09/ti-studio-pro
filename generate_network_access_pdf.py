# -*- coding: utf-8 -*-
"""
Generates an executive PDF guide for TI Studio Pro Web Server Edition
Network Access, Remote Tailnet & IFMIS Exit Node Configuration.
"""
import os
import sys
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import inch, cm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, PageBreak, HRFlowable
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT, TA_JUSTIFY
from reportlab.pdfgen import canvas


class NumberedCanvas(canvas.Canvas):
    """Adds running headers and footers with two-pass page count calculation."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_header_footer(num_pages)
            super().showPage()
        super().save()

    def draw_header_footer(self, page_count):
        self.saveState()
        
        # Suppress running header on first page
        if self._pageNumber > 1:
            self.setFont("Helvetica-Bold", 8)
            self.setFillColor(colors.HexColor("#4A5568"))
            self.drawString(54, A4[1] - 36, "TI STUDIO PRO — WEB SERVER EDITION")
            self.setFont("Helvetica", 8)
            self.drawRightString(A4[0] - 54, A4[1] - 36, "NETWORK ACCESS & IFMIS GATEWAY MANUAL")
            self.setStrokeColor(colors.HexColor("#CBD5E0"))
            self.setLineWidth(0.75)
            self.line(54, A4[1] - 42, A4[0] - 54, A4[1] - 42)

        # Footer on all pages
        self.setStrokeColor(colors.HexColor("#CBD5E0"))
        self.setLineWidth(0.75)
        self.line(54, 45, A4[0] - 54, 45)
        
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#718096"))
        self.drawString(54, 32, "Confidential — For Internal Audit & Treasury Inspection Teams Only")
        page_text = f"Page {self._pageNumber} of {page_count}"
        self.drawRightString(A4[0] - 54, 32, page_text)
        self.restoreState()


def build_pdf(filename):
    doc = SimpleDocTemplate(
        filename,
        pagesize=A4,
        leftMargin=54,
        rightMargin=54,
        topMargin=54,
        bottomMargin=54
    )

    styles = getSampleStyleSheet()

    # Custom Palette
    C_PRIMARY = colors.HexColor("#1A365D")    # Dark Navy
    C_SECONDARY = colors.HexColor("#2B6CB0")  # Cobalt Blue
    C_ACCENT = colors.HexColor("#2C5282")     # Medium Blue
    C_SUCCESS = colors.HexColor("#22543D")    # Forest Green
    C_BG_LIGHT = colors.HexColor("#F7FAFC")   # Off-white table bg
    C_BORDER = colors.HexColor("#E2E8F0")     # Light gray border
    C_TEXT = colors.HexColor("#2D3748")       # Charcoal
    C_MUTED = colors.HexColor("#718096")      # Slate gray

    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=20,
        leading=24,
        textColor=C_PRIMARY,
        spaceAfter=4,
        alignment=TA_LEFT
    )

    subtitle_style = ParagraphStyle(
        'DocSubtitle',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=11,
        leading=15,
        textColor=C_SECONDARY,
        spaceAfter=14,
        alignment=TA_LEFT
    )

    h1_style = ParagraphStyle(
        'Heading1_Custom',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=17,
        textColor=C_PRIMARY,
        spaceBefore=14,
        spaceAfter=6,
        keepWithNext=True
    )

    h2_style = ParagraphStyle(
        'Heading2_Custom',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=10.5,
        leading=14,
        textColor=C_ACCENT,
        spaceBefore=10,
        spaceAfter=4,
        keepWithNext=True
    )

    body_style = ParagraphStyle(
        'Body_Custom',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9.5,
        leading=13.5,
        textColor=C_TEXT,
        spaceAfter=6
    )

    body_bold = ParagraphStyle(
        'Body_Bold',
        parent=body_style,
        fontName='Helvetica-Bold'
    )

    callout_style = ParagraphStyle(
        'Callout',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9,
        leading=13,
        textColor=C_TEXT
    )

    table_header = ParagraphStyle(
        'TableHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        textColor=colors.white,
        alignment=TA_LEFT
    )

    table_cell = ParagraphStyle(
        'TableCell',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11.5,
        textColor=C_TEXT
    )

    table_cell_code = ParagraphStyle(
        'TableCellCode',
        parent=styles['Normal'],
        fontName='Courier-Bold',
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#1A202C")
    )

    story = []

    # ── Header Banner ────────────────────────────────────────────────────────
    story.append(Paragraph("TI Studio Pro — Web Server Edition", title_style))
    story.append(Paragraph("<b>Network Access, Remote Tailnet & IFMIS Exit Node Gateway Manual</b>", subtitle_style))
    
    meta_table_data = [
        [
            Paragraph("<b>Host Server Node:</b> ti-studio (Dedicated Desktop)", body_style),
            Paragraph("<b>Static Tailscale IP:</b> 100.85.85.92", body_style)
        ],
        [
            Paragraph("<b>Office LAN IPv4:</b> 172.18.108.105 (Gigabit Ethernet)", body_style),
            Paragraph("<b>MagicDNS Domain:</b> ti-studio.tailfee24a.ts.net", body_style)
        ],
        [
            Paragraph("<b>Service Listening Port:</b> 8080 (TCP / HTTP)", body_style),
            Paragraph("<b>Exit Node Routing:</b> ACTIVE (Routes traffic through Office LAN)", body_style)
        ]
    ]
    t_meta = Table(meta_table_data, colWidths=[240, 248])
    t_meta.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor("#EDF2F7")),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor("#CBD5E0")),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(t_meta)
    story.append(Spacer(1, 10))

    # ── Section 1: Executive Access Matrix ───────────────────────────────────
    story.append(Paragraph("1. Master Access Directory & Connection Matrix", h1_style))
    story.append(HRFlowable(width="100%", thickness=1, color=C_PRIMARY, spaceBefore=0, spaceAfter=8))
    story.append(Paragraph("The platform is engineered to serve auditors across three operational environments depending on physical location and connectivity requirements:", body_style))

    matrix_data = [
        [
            Paragraph("Scenario / Connection Mode", table_header),
            Paragraph("Target Audience & Benefits", table_header),
            Paragraph("Exact Connection URL", table_header)
        ],
        [
            Paragraph("<b>1. Local Office Network</b><br/><font color='#718096' size=7.5>Direct LAN / Office Wi-Fi</font>", table_cell),
            Paragraph("<b>Fastest (~1 Gbps)</b>. Zero internet lag. Ideal for merging multi-gigabyte Excel files & downloading huge audit reports.", table_cell),
            Paragraph("<b>Suite:</b> <font color='#2B6CB0'>http://172.18.108.105:8080</font><br/><b>Admin:</b> <font color='#2B6CB0'>http://172.18.108.105:8080/admin</font>", table_cell_code)
        ],
        [
            Paragraph("<b>2. Remote with Tailscale</b><br/><font color='#718096' size=7.5>Encrypted Private Mesh + Exit Node</font>", table_cell),
            Paragraph("<b>Private & Encrypted</b>. Permanent static IP (never changes). Unlocks <b>IFMIS Treasury Portal access</b> from outside the office.", table_cell),
            Paragraph("<b>Static IP:</b> <font color='#2B6CB0'>http://100.85.85.92:8080</font><br/><b>Domain:</b> <font color='#2B6CB0'>http://ti-studio.tailfee24a.ts.net:8080</font><br/><b>Admin:</b> <font color='#2B6CB0'>http://100.85.85.92:8080/admin</font>", table_cell_code)
        ],
        [
            Paragraph("<b>3. Remote without Tailscale</b><br/><font color='#718096' size=7.5>Public Web Link (Funnel)</font>", table_cell),
            Paragraph("<b>Zero-install web link</b>. Accessible from any external PC, tablet, or phone over public internet with SSL padlock.", table_cell),
            Paragraph("<b>Public HTTPS:</b> <font color='#2B6CB0'>https://ti-studio.tailfee24a.ts.net</font><br/><b>Admin:</b> <font color='#2B6CB0'>https://ti-studio.tailfee24a.ts.net/admin</font>", table_cell_code)
        ]
    ]

    t_matrix = Table(matrix_data, colWidths=[130, 175, 183])
    t_matrix.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), C_PRIMARY),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('GRID', (0, 0), (-1, -1), 0.5, C_BORDER),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, C_BG_LIGHT]),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
    ]))
    story.append(t_matrix)
    story.append(Spacer(1, 10))

    # ── Section 2: IFMIS Exit Node Operation ─────────────────────────────────
    story.append(Paragraph("2. Accessing IFMIS MP Treasury Portal Remotely via Exit Node", h1_style))
    story.append(HRFlowable(width="100%", thickness=1, color=C_PRIMARY, spaceBefore=0, spaceAfter=8))
    
    story.append(Paragraph(
        "The Madhya Pradesh State Treasury Department portal (<b>IFMIS</b> / <code>mptreasury.gov.in</code>) is firewalled and restricted to approved office networks. Because the <b>ti-studio</b> host desktop is configured and actively approved as an <b>Exit Node</b>, auditors can route their laptops' traffic through this machine to gain full access from home or travel.",
        body_style
    ))

    exit_steps = [
        [
            Paragraph("<b>Step 1</b>", table_cell_code),
            Paragraph("<b>Connect Tailscale on Laptop:</b> Ensure Tailscale is installed and signed in on the auditor's laptop.", table_cell)
        ],
        [
            Paragraph("<b>Step 2</b>", table_cell_code),
            Paragraph("<b>Select Exit Node:</b> Right-click the Tailscale icon in the Windows Taskbar System Tray &rarr; go to <b>Exit Nodes</b> &rarr; select <b>ti-studio</b>.<br/><i>(CLI Shortcut: <code>tailscale set --exit-node=ti-studio</code>)</i>", table_cell)
        ],
        [
            Paragraph("<b>Step 3</b>", table_cell_code),
            Paragraph("<b>Access IFMIS & Audit Suite:</b> The auditor's laptop now browses through the treasury office IP (<code>172.18.108.105</code>). You can now open both the official <b>IFMIS Portal</b> (<code>https://mptreasury.gov.in</code>) and <b>TI Studio Pro</b> (<code>http://100.85.85.92:8080</code>) simultaneously without IP blocks.", table_cell)
        ],
        [
            Paragraph("<b>Step 4</b>", table_cell_code),
            Paragraph("<b>Disconnect Exit Node:</b> When finished, click Tailscale icon &rarr; <b>Exit Nodes</b> &rarr; select <b>None</b> to return to normal residential internet routing.", table_cell)
        ]
    ]
    t_exit = Table(exit_steps, colWidths=[55, 433])
    t_exit.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor("#EDF2F7")),
        ('GRID', (0, 0), (-1, -1), 0.5, C_BORDER),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(t_exit)
    story.append(Spacer(1, 12))

    # ── Section 3: Server Storage & Admin Purge Governance ───────────────────
    story.append(Paragraph("3. Administrator Workspace Storage Governance & Database Purging", h1_style))
    story.append(HRFlowable(width="100%", thickness=1, color=C_PRIMARY, spaceBefore=0, spaceAfter=8))

    story.append(Paragraph(
        "Each auditor operates within a strictly isolated, encrypted directory at <code>USER_DATA/workspaces/&lt;username&gt;/</code>. Merged Treasury SQLite databases (<code>payments.db</code>) can range between <b>1.5 GB to 5.5+ GB</b> per auditor. Administrators have full live visibility and selective purge tools at <code>http://100.85.85.92:8080/admin</code>.",
        body_style
    ))

    storage_guide_data = [
        [
            Paragraph("Purge Operation Type", table_header),
            Paragraph("Files Cleaned & Disk Space Reclaimed", table_header),
            Paragraph("Account Safety & Impact", table_header)
        ],
        [
            Paragraph("<b>Purge Treasury Databases Only</b><br/><font color='#D69E2E'>[Recommended]</font>", table_cell),
            Paragraph("Deletes merged SQLite databases (<code>payments.db</code>) under <code>data/</code> subfolders. Reclaims <b>gigabytes</b> of heavy host storage instantly.", table_cell),
            Paragraph("<b>100% Safe.</b> User account, uploads, and saved export reports are kept intact.", table_cell)
        ],
        [
            Paragraph("<b>Purge Raw Uploaded Files Only</b>", table_cell),
            Paragraph("Removes raw staging Excel (.xlsx) and CSV files from <code>uploads/</code> to clear staging clutter.", table_cell),
            Paragraph("Safe. Does not touch merged analysis databases or reports.", table_cell)
        ],
        [
            Paragraph("<b>Complete Workspace Reset</b><br/><font color='#E53E3E'>[Wipe to 0 KB]</font>", table_cell),
            Paragraph("Wipes all uploads, databases, temp caches, and generated exports down to 0 KB.", table_cell),
            Paragraph("<b>Credentials Protected.</b> Login username, password, and permissions remain active.", table_cell)
        ],
        [
            Paragraph("<b>User Account Deletion</b>", table_cell),
            Paragraph("Removes user credentials from SQLite DB and automatically deletes isolated workspace from disk.", table_cell),
            Paragraph("Prevents orphaned gigabytes from accumulating on the host hard drive.", table_cell)
        ]
    ]
    t_storage = Table(storage_guide_data, colWidths=[140, 208, 140])
    t_storage.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), C_ACCENT),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('GRID', (0, 0), (-1, -1), 0.5, C_BORDER),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, C_BG_LIGHT]),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
    ]))
    story.append(t_storage)
    story.append(Spacer(1, 10))

    # ── Section 4: Operational Rules & Host Architecture ─────────────────────
    story.append(Paragraph("4. Technical Maintenance & Fail-Safe FAQ", h1_style))
    story.append(HRFlowable(width="100%", thickness=1, color=C_PRIMARY, spaceBefore=0, spaceAfter=8))

    faq_data = [
        [
            Paragraph("<b>Q: Will the IP <code>100.85.85.92</code> change if the office router reboots?</b><br/>"
                      "<b>A: NO.</b> Tailscale assigns a static virtual Carrier-Grade NAT IP to the desktop. Even if office Ethernet switches to Wi-Fi or reboots with a new local IP, <code>100.85.85.92</code> remains permanently fixed.", body_style)
        ],
        [
            Paragraph("<b>Q: How do we transfer the tool to another PC without losing auditor passwords?</b><br/>"
                      "<b>A: Dual-Layer Portability.</b> The automated backup script (<code>do_backup.py</code>) now explicitly preserves <code>USER_DATA/auth/users.db</code> in every zip snapshot. In addition, an auto-syncing JSON registry at <code>infrastructure/users_registry.json</code> guarantees credentials auto-restore on any new machine on first launch.", body_style)
        ],
        [
            Paragraph("<b>Q: Why did Firefox show 'Server Not Found' when using short names?</b><br/>"
                      "<b>A:</b> Firefox enables DNS-over-HTTPS (DoH) by default, querying Cloudflare rather than local Tailscale DNS. Use the direct IP (<code>http://100.85.85.92:8080</code>) or the full MagicDNS domain (<code>http://ti-studio.tailfee24a.ts.net:8080</code>) to connect reliably.", body_style)
        ],
        [
            Paragraph("<b>Q: How do I restart the server if configuration files are modified?</b><br/>"
                      "<b>A:</b> In the running console window, press <code>Ctrl + C</code> to terminate the process, then double-click <code>START_SERVER.bat</code>. Python reloads all compiled modules fresh into RAM.", body_style)
        ]
    ]
    t_faq = Table(faq_data, colWidths=[488])
    t_faq.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor("#F7FAFC")),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor("#CBD5E0")),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 9),
        ('RIGHTPADDING', (0, 0), (-1, -1), 9),
    ]))
    story.append(t_faq)

    # Build document
    doc.build(story, canvasmaker=NumberedCanvas)
    print(f"SUCCESS: Document compiled to {filename}")


if __name__ == "__main__":
    out_pdf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "TI_Studio_Pro_Network_Access_Guide.pdf")
    build_pdf(out_pdf)
