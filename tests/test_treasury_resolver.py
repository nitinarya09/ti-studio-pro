import pytest
from services.treasury_helper import TreasuryResolver

def test_treasury_normalization():
    # Chatarpur variations
    assert TreasuryResolver.normalize_code("CHA") == "060"
    assert TreasuryResolver.normalize_code("Chatarpur") == "060"
    assert TreasuryResolver.normalize_code("Chattarpur") == "060"
    assert TreasuryResolver.normalize_code("Chhatarpur") == "060"
    assert TreasuryResolver.normalize_code("060") == "060"
    assert TreasuryResolver.normalize_code(60) == "060"
    assert TreasuryResolver.normalize_code("60") == "060"

    # Gwalior variations
    assert TreasuryResolver.normalize_code("GWL") == "140"
    assert TreasuryResolver.normalize_code("Gwalior") == "140"
    assert TreasuryResolver.normalize_code("140") == "140"
    assert TreasuryResolver.normalize_code(140) == "140"

    # Vidisha variations
    assert TreasuryResolver.normalize_code("VID") == "450"
    assert TreasuryResolver.normalize_code("Vidisha") == "450"
    assert TreasuryResolver.normalize_code("450") == "450"

    # Ashoknagar
    assert TreasuryResolver.normalize_code("ASH") == "470"
    assert TreasuryResolver.normalize_code("Ashoknagar") == "470"

    # Jabalpur
    assert TreasuryResolver.normalize_code("JBP") == "180"
    assert TreasuryResolver.normalize_code("Jabalpur") == "180"


def test_treasury_aliases():
    cha_aliases = TreasuryResolver.get_aliases("060")
    assert "cha" in cha_aliases
    assert "060" in cha_aliases
    assert "chatarpur" in cha_aliases
    assert "chattarpur" in cha_aliases
    assert "chhatarpur" in cha_aliases

    gwl_aliases = TreasuryResolver.get_aliases("140")
    assert "gwl" in gwl_aliases
    assert "140" in gwl_aliases
    assert "gwalior" in gwl_aliases


def test_extract_treasury_from_row():
    # From Voucher_Number with slash
    row1 = {"Voucher_Number": "060/2013/012025-26/0001"}
    code1, _ = TreasuryResolver.extract_treasury_from_row(row1)
    assert code1 == "060"

    row2 = {"Voucher No": "140/2245/05_2022/0018"}
    code2, _ = TreasuryResolver.extract_treasury_from_row(row2)
    assert code2 == "140"

    # From Voucher_Number with abbreviation
    row3 = {"Voucher_Number": "CHA/2202/03_2024/0055"}
    code3, _ = TreasuryResolver.extract_treasury_from_row(row3)
    assert code3 == "060"

    # From direct Treasury columns
    row4 = {"Treasury_Name": "Chattarpur", "Voucher_No": "55"}
    code4, _ = TreasuryResolver.extract_treasury_from_row(row4)
    assert code4 == "060"

    # From DDO Code
    row5 = {"DDO_Code": "06001001", "Voucher_No": "12"}
    code5, _ = TreasuryResolver.extract_treasury_from_row(row5)
    assert code5 == "060"


def test_extract_treasury_from_folder_name():
    f1 = "10288_060_8443_012025-26_0013"
    code1, _ = TreasuryResolver.extract_treasury_from_folder_name(f1)
    assert code1 == "060"

    f2 = "1201284_140_2245_012025-26_0018"
    code2, _ = TreasuryResolver.extract_treasury_from_folder_name(f2)
    assert code2 == "140"

    f3 = "060_8443_012025-26_0013"
    code3, _ = TreasuryResolver.extract_treasury_from_folder_name(f3)
    assert code3 == "060"


def test_verify_folder_treasury_isolation():
    f_cha = "10288_060_8443_012025-26_0013"
    f_gwl = "1201284_140_2245_012025-26_0018"

    # Chatarpur folder belongs to 060, NOT 140
    assert TreasuryResolver.verify_folder_treasury(f_cha, "060") is True
    assert TreasuryResolver.verify_folder_treasury(f_cha, "CHA") is True
    assert TreasuryResolver.verify_folder_treasury(f_cha, "Chatarpur") is True
    assert TreasuryResolver.verify_folder_treasury(f_cha, "140") is False  # Rejected!
    assert TreasuryResolver.verify_folder_treasury(f_cha, "Gwalior") is False  # Rejected!

    # Gwalior folder belongs to 140, NOT 060
    assert TreasuryResolver.verify_folder_treasury(f_gwl, "140") is True
    assert TreasuryResolver.verify_folder_treasury(f_gwl, "GWL") is True
    assert TreasuryResolver.verify_folder_treasury(f_gwl, "060") is False  # Rejected!
    assert TreasuryResolver.verify_folder_treasury(f_gwl, "Chatarpur") is False  # Rejected!


def test_is_directory_for_treasury():
    # Chatarpur check
    assert TreasuryResolver.is_directory_for_treasury(r"D:\TI STUDIO DATA\nitin\CHA", "060") is True
    assert TreasuryResolver.is_directory_for_treasury(r"C:\Users\nitin\Desktop\TI Studio\pawan_kumar\Chattarpur", "060") is True
    assert TreasuryResolver.is_directory_for_treasury(r"D:\TI STUDIO DATA\nitin\Gwalior", "060") is False
    assert TreasuryResolver.is_directory_for_treasury(r"D:\TI STUDIO DATA\nitin\Vidisha", "060") is False

    # Gwalior check
    assert TreasuryResolver.is_directory_for_treasury(r"D:\TI STUDIO DATA\nitin\Gwalior", "140") is True
    assert TreasuryResolver.is_directory_for_treasury(r"D:\TI STUDIO DATA\nitin\CHA", "140") is False


def test_multi_treasury_verification():
    # Folder in Sagar with no embedded code in name
    f_sagar = r"D:\TI STUDIO DATA\nitin\Sagar\1019735_0102"
    f_gwl = r"D:\TI STUDIO DATA\nitin\Gwalior\1019735_0102"
    f_chi = r"D:\TI STUDIO DATA\nitin\Chhindwara\1019735_0102"

    allowed_target = {"070", "330"}  # Chhindwara and Sagar allowed

    assert TreasuryResolver.verify_folder_treasury(f_sagar, allowed_target) is True
    assert TreasuryResolver.verify_folder_treasury(f_chi, allowed_target) is True
    assert TreasuryResolver.verify_folder_treasury(f_gwl, allowed_target) is False  # Gwalior blocked!

    assert TreasuryResolver.is_directory_for_treasury(r"D:\TI STUDIO DATA\nitin\Sagar", allowed_target) is True
    assert TreasuryResolver.is_directory_for_treasury(r"D:\TI STUDIO DATA\nitin\Chhindwara", allowed_target) is True
    assert TreasuryResolver.is_directory_for_treasury(r"D:\TI STUDIO DATA\nitin\Gwalior", allowed_target) is False

