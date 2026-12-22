# -*- coding: utf-8 -*-
"""
Duplicate Voucher File Detector for Flag 4
Scans downloaded voucher directories for duplicate/similar files
within the same account payment group (Account Number + Amount Paid).
"""
import os
import sys
import json
import hashlib
import pandas as pd
from datetime import datetime
from PIL import Image
import pdfplumber
import difflib
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

# Cache to avoid re-parsing files
_FILE_PAGES_CACHE = {}
_CACHE_LOCK = threading.Lock()
_PDF_LOCK = threading.Lock()


def calculate_sha256(file_path):
    """Calculates SHA-256 hash of a file."""
    hash_sha256 = hashlib.sha256()
    try:
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hash_sha256.update(chunk)
        return hash_sha256.hexdigest()
    except Exception:
        return None

def calculate_dhash(image: Image.Image, hash_size=8) -> str:
    """Calculates difference hash (dHash) for visual matching fallback."""
    try:
        resample = Image.Resampling.BILINEAR
    except AttributeError:
        resample = Image.BILINEAR
    img = image.convert('L').resize((hash_size + 1, hash_size), resample)
    pixels = list(img.getdata())
    width = hash_size + 1
    diff = []
    for y in range(hash_size):
        for x in range(hash_size):
            pixel_left = pixels[y * width + x]
            pixel_right = pixels[y * width + x + 1]
            diff.append(pixel_left > pixel_right)
    decimal_val = 0
    hash_string = ""
    for index, value in enumerate(diff):
        if value:
            decimal_val += 2 ** (index % 8)
        if index % 8 == 7:
            hash_string += f"{decimal_val:02x}"
            decimal_val = 0
    return hash_string

def hamming_distance(hash1, hash2):
    """Calculates Hamming distance between two hex hashes."""
    try:
        val1 = int(hash1, 16)
        val2 = int(hash2, 16)
        return bin(val1 ^ val2).count('1')
    except Exception:
        return 999

def calculate_dhashes_4_angles(pil_img: Image.Image) -> list:
    """Calculates difference hash (dHash) across all 4 cardinal rotations (0, 90, 180, 270 degrees)."""
    hashes = []
    curr = pil_img
    for i in range(4):
        if i > 0:
            try:
                curr = curr.transpose(Image.Transpose.ROTATE_90)
            except AttributeError:
                curr = curr.transpose(Image.ROTATE_90)
        hashes.append(calculate_dhash(curr))
    return hashes

def min_hamming_distance_4_angles(dhashes1, dhashes2) -> int:
    """Calculates minimum Hamming distance across all orthogonal orientations."""
    min_dist = 999
    if not isinstance(dhashes1, list): dhashes1 = [dhashes1]
    if not isinstance(dhashes2, list): dhashes2 = [dhashes2]
    for h1 in dhashes1:
        for h2 in dhashes2:
            d = hamming_distance(h1, h2)
            if d < min_dist:
                min_dist = d
                if min_dist <= 4:
                    return min_dist
    return min_dist

def get_page_sift_cache(page_dict_or_img):
    """
    Retrieves or pre-computes SIFT keypoints, descriptors, and 500px working image for a page.
    Caches results on the page dictionary for blazingly fast O(1) reuse across all pair evaluations.
    """
    if isinstance(page_dict_or_img, dict) and "sift_cache" in page_dict_or_img:
        return page_dict_or_img["sift_cache"]

    pil_img = page_dict_or_img["content"] if isinstance(page_dict_or_img, dict) else page_dict_or_img
    try:
        import cv2
        import numpy as np
        try:
            cv2.setNumThreads(0)
        except Exception:
            pass

        img = np.array(pil_img.convert('L'))
        h, w = img.shape
        if h > 500:
            img = cv2.resize(img, (int(w * (500.0 / h)), 500))

        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
        img_e = clahe.apply(img)
        g = cv2.GaussianBlur(img_e, (0, 0), 2.0)
        img_sharp = cv2.addWeighted(img_e, 1.5, g, -0.5, 0)

        sift = cv2.SIFT_create(nfeatures=800)
        kp, des = sift.detectAndCompute(img_sharp, None)
        
        dhashes = calculate_dhashes_4_angles(pil_img)
        dhash_val = dhashes[0] if dhashes else calculate_dhash(pil_img)

        cache = {
            "img": img,
            "kp": kp,
            "des": des,
            "dhash": dhash_val,
            "dhashes": dhashes
        }
        if isinstance(page_dict_or_img, dict):
            page_dict_or_img["sift_cache"] = cache
        return cache
    except Exception:
        dhash_val = calculate_dhash(pil_img) if isinstance(pil_img, Image.Image) else ""
        dhashes = [dhash_val] if dhash_val else []
        return {
            "img": None,
            "kp": None,
            "des": None,
            "dhash": dhash_val,
            "dhashes": dhashes
        }

def are_images_similar_opencv(page1_item, page2_item) -> bool:
    """
    Fast Pyramidal Visual Page Matcher with 4-Angle Rotation Invariance (0°, 90°, 180°, 270°).
    1. Early Rejection: 4-Angle 64-bit dHash Hamming distance filter (0.001 ms).
    2. Rotation-Invariant SIFT FLANN Matcher & RANSAC Homography (Perspective layout verification).
    3. Aligned Text/Ink IoU Overlap.
    """
    try:
        import cv2
        import numpy as np

        c1 = get_page_sift_cache(page1_item)
        c2 = get_page_sift_cache(page2_item)

        d1 = c1.get("dhashes") or [c1.get("dhash", "")]
        d2 = c2.get("dhashes") or [c2.get("dhash", "")]
        min_dist = min_hamming_distance_4_angles(d1, d2)

        # Tier 1: Fast Early Rejection (0.001 ms) if page layouts are completely unrelated across all orientations
        if min_dist > 24:
            return False

        des1, des2 = c1["des"], c2["des"]
        if des1 is None or des2 is None or len(des1) < 5 or len(des2) < 5:
            return min_dist <= 4

        flann = cv2.FlannBasedMatcher(dict(algorithm=1, trees=5), dict(checks=30))
        m_tuples = flann.knnMatch(des1, des2, k=2)
        good = [m[0] for m in m_tuples if len(m) == 2 and m[0].distance < 0.8 * m[1].distance]

        if len(good) >= 4:
            src_pts = np.float32([c1["kp"][m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
            dst_pts = np.float32([c2["kp"][m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
            M, mask = cv2.findHomography(dst_pts, src_pts, cv2.RANSAC, 5.0)
            if mask is not None:
                inliers = int(np.sum(mask))
                if inliers >= 30:
                    h1, w1 = c1["img"].shape
                    img2_warped = cv2.warpPerspective(c2["img"], M, (w1, h1))

                    c1_crop = c1["img"][int(h1 * 0.15):int(h1 * 0.85), int(w1 * 0.15):int(w1 * 0.85)]
                    c2_crop = img2_warped[int(h1 * 0.15):int(h1 * 0.85), int(w1 * 0.15):int(w1 * 0.85)]

                    b1 = cv2.adaptiveThreshold(c1_crop, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 15, 5)
                    b2 = cv2.adaptiveThreshold(c2_crop, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 15, 5)

                    ink_intersection = cv2.bitwise_and(b1, b2)
                    ink_union = cv2.bitwise_or(b1, b2)

                    ink_iou = (np.count_nonzero(ink_intersection) / float(np.count_nonzero(ink_union) + 1e-5)) * 100.0
                    # Requires geometric layout inliers AND aligned text/content overlap >= 25%
                    if ink_iou >= 25.0:
                        return True

        return min_dist <= 4
    except Exception:
        h1 = c1["dhash"] if "c1" in locals() and isinstance(c1, dict) and "dhash" in c1 else calculate_dhash(page1_item)
        h2 = c2["dhash"] if "c2" in locals() and isinstance(c2, dict) and "dhash" in c2 else calculate_dhash(page2_item)
        return hamming_distance(h1, h2) <= 4

def are_texts_similar(text1, text2):
    """Returns True if the characters in two texts match above a 95% threshold."""
    c1 = "".join(c for c in text1 if c.isalnum())
    c2 = "".join(c for c in text2 if c.isalnum())
    if c1 == c2:
        return True
    len1, len2 = len(c1), len(c2)
    if len1 == 0 or len2 == 0:
        return False
    if min(len1, len2) / max(len1, len2) < 0.9:
        return False
    return difflib.SequenceMatcher(None, c1, c2).ratio() >= 0.95

def get_file_pages(file_path):
    """Parses a file and returns page-level text or image representations."""
    global _FILE_PAGES_CACHE, _CACHE_LOCK, _PDF_LOCK
    with _CACHE_LOCK:
        if file_path in _FILE_PAGES_CACHE:
            return _FILE_PAGES_CACHE[file_path]

    pages_data = []
    ext = os.path.splitext(file_path)[1].lower()

    if ext == ".pdf":
        try:
            # pdfplumber/pypdfium2 native C rendering is not thread-safe.
            # Synchronize PDF operations via _PDF_LOCK to prevent access violations.
            with _PDF_LOCK:
                with pdfplumber.open(file_path) as pdf:
                    for idx, page in enumerate(pdf.pages):
                        text = None
                        try:
                            text = page.extract_text()
                        except Exception as e_txt:
                            print(f"Error extracting text from PDF page {idx + 1} of {file_path}: {e_txt}")

                        if text and len(text.strip()) > 50:
                            pages_data.append({
                                "type": "text",
                                "content": text.strip().lower(),
                                "page_num": idx + 1
                            })

                        # Also generate image representation so PDF pages can be visually compared with JPG/PNG image files
                        try:
                            if (hasattr(page, "width") and hasattr(page, "height") and 
                                page.width and page.height and page.width > 0 and page.height > 0):
                                im = page.to_image(resolution=72)
                                if im is not None and getattr(im, "original", None) is not None:
                                    pil_img = im.original.copy()
                                    pages_data.append({
                                        "type": "image",
                                        "content": pil_img,
                                        "dhash": calculate_dhash(pil_img),
                                        "page_num": idx + 1
                                    })
                        except Exception as e:
                            print(f"Error rendering PDF page to image for {file_path} page {idx + 1}: {e}")
        except Exception as e:
            print(f"Error parsing PDF file {file_path}: {e}")

    elif ext in (".png", ".jpg", ".jpeg", ".bmp", ".gif"):
        try:
            with Image.open(file_path) as img:
                pil_img = img.copy()
                pages_data.append({
                    "type": "image",
                    "content": pil_img,
                    "dhash": calculate_dhash(pil_img),
                    "page_num": 1
                })
        except Exception as e:
            print(f"Error parsing image file {file_path}: {e}")

    with _CACHE_LOCK:
        _FILE_PAGES_CACHE[file_path] = pages_data
    return pages_data

def is_party_details_file(filename):
    """Returns True if the file contains 'bill_party_' or 'party_details'."""
    fn_low = str(filename).lower()
    return "bill_party_" in fn_low or "party_details" in fn_low

def is_attachment_file(filename):
    """Returns True if the filename contains 'attachment' or common misspelled variations."""
    fn_low = str(filename).lower()
    keywords = ["attachment", "atachment", "attachement", "attchment", "attachmnet", "attach"]
    return any(kw in fn_low for kw in keywords)

def _process_group_worker(acc_amt_tuple, group, sr_col, vch_col, existing_dirs):
    """
    Independent worker function for a single group.
    Ensures complete thread-isolation so match results from different groups never mix.
    """
    acc, amt = acc_amt_tuple
    if len(group) < 2:
        return []

    voucher_infos = []
    for idx, row in group.iterrows():
        sr_val = str(row[sr_col]).strip().split(".")[0] if sr_col and pd.notna(row[sr_col]) else str(idx + 1)
        raw_vch = str(row[vch_col]).strip()
        clean_vch = raw_vch.replace('/', '_')

        found_folder = None
        for dname, dpath in existing_dirs:
            if dname == f"{sr_val}_{clean_vch}" or dname.endswith(f"_{clean_vch}") or dname == clean_vch:
                found_folder = dpath
                break

        if found_folder:
            files_data = []
            for fname in os.listdir(found_folder):
                fname_low = fname.lower()
                # Ignore marker files, epay status files, and party details files completely
                if fname == "SUCCESS.marker" or fname_low.startswith("epay_") or fname_low.startswith("epay") or is_party_details_file(fname):
                    continue
                fpath = os.path.join(found_folder, fname)
                if os.path.isfile(fpath):
                    fsize = os.path.getsize(fpath)
                    if fsize < 100:
                        continue
                    fhash = calculate_sha256(fpath)
                    files_data.append({
                        "filename": fname,
                        "filepath": fpath,
                        "size": fsize,
                        "sha256": fhash
                    })
            if files_data:
                voucher_infos.append({
                    "sr_no": sr_val,
                    "voucher_no": raw_vch,
                    "folder": found_folder,
                    "files": files_data
                })

    group_matches = []
    if len(voucher_infos) >= 2:
        for i in range(len(voucher_infos)):
            for j in range(i + 1, len(voucher_infos)):
                v1 = voucher_infos[i]
                v2 = voucher_infos[j]

                for f1 in v1["files"]:
                    for f2 in v2["files"]:
                        match_type = None

                        ext1 = os.path.splitext(f1["filename"])[1].lower()
                        ext2 = os.path.splitext(f2["filename"])[1].lower()
                        supported_exts = {".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".gif"}

                        is_supported1 = ext1 in supported_exts
                        is_supported2 = ext2 in supported_exts
                        is_mptc = f1["filename"].lower().startswith("show_mptc") or f2["filename"].lower().startswith("show_mptc")

                        if not is_supported1 or not is_supported2 or is_mptc:
                            if f1["sha256"] and f2["sha256"] and f1["sha256"] == f2["sha256"]:
                                match_type = "SHA-256 Hash Match"

                        elif f1["sha256"] and f2["sha256"] and f1["sha256"] == f2["sha256"]:
                            match_type = "SHA-256 Hash Match"

                        else:
                            pages1 = get_file_pages(f1["filepath"])
                            pages2 = get_file_pages(f2["filepath"])

                            for p1 in pages1:
                                for p2 in pages2:
                                    if p1["type"] == "text" and p2["type"] == "text":
                                        if are_texts_similar(p1["content"], p2["content"]):
                                            match_type = f"Page Text Match (Page {p1['page_num']} vs Page {p2['page_num']})"
                                            break
                                    elif p1["type"] in ("image", "hash") and p2["type"] in ("image", "hash"):
                                        if p1["type"] == "image" and p2["type"] == "image":
                                            if are_images_similar_opencv(p1, p2):
                                                match_type = f"Visual Page Match (Page {p1['page_num']} vs Page {p2['page_num']})"
                                                break
                                        else:
                                            h1 = p1.get("dhash") or p1["content"]
                                            h2 = p2.get("dhash") or p2["content"]
                                            if hamming_distance(h1, h2) <= 4:
                                                match_type = f"Visual Page Match (Page {p1['page_num']} vs Page {p2['page_num']})"
                                                break
                                if match_type:
                                    break

                        if match_type:
                            group_matches.append({
                                "account": acc,
                                "amount": amt,
                                "voucher_1": v1["voucher_no"],
                                "sr_no_1": v1["sr_no"],
                                "file_1": f1["filename"],
                                "voucher_2": v2["voucher_no"],
                                "sr_no_2": v2["sr_no"],
                                "file_2": f2["filename"],
                                "match_type": match_type,
                                "file_size": f1["size"],
                                "sha256": f1["sha256"] or f2["sha256"] or "N/A"
                            })

    return group_matches

def run_duplicate_detection(df, max_workers=4, progress_callback=None, stop_event=None):
    """
    Scans downloaded voucher directories, groups rows by Account Number and Amount Paid,
    and compares files across vouchers within each group page-by-page.
    Supports configurable thread-isolated parallel group checking and instant stop_event cancellation.
    Generates Duplicate_Detection_Report.txt.
    """
    global _FILE_PAGES_CACHE
    _FILE_PAGES_CACHE.clear()

    if df is None or getattr(df, 'empty', True):
        raise ValueError("No data available for duplicate voucher detection.")

    if progress_callback:
        progress_callback(5, "Resolving data columns and settings...")

    # Resolve columns dynamically
    columns = list(df.columns)
    norm_map = {c.lower().replace(" ", "").replace("_", "").replace(".", "").replace("-", ""): c for c in columns}

    acc_col = next((norm_map[cand] for cand in ["accountnumber", "accountno", "accno", "accnumber"] if cand in norm_map), None)
    amt_col = next((norm_map[cand] for cand in ["amountpaid", "amount", "amtpaid"] if cand in norm_map), None)
    vch_col = next((norm_map[cand] for cand in ["vouchernumber", "voucherno", "vchno", "voucher"] if cand in norm_map), None)
    sr_col = next((norm_map[cand] for cand in ["srno", "sr_no", "sno", "s_no", "serial", "serialno", "serialnumber"] if cand in norm_map), None)

    if not acc_col: acc_col = next((c for c in columns if "account" in c.lower() or "acc" in c.lower()), None)
    if not amt_col: amt_col = next((c for c in columns if "amount" in c.lower() or "amt" in c.lower()), None)
    if not vch_col: vch_col = next((c for c in columns if "voucher" in c.lower() or "vch" in c.lower()), None)
    if not sr_col: sr_col = next((c for c in columns if "sr" in c.lower() or "serial" in c.lower()), None)

    if not acc_col or not amt_col or not vch_col:
        raise ValueError(f"Could not resolve required columns (Account Number, Amount Paid, Voucher Number). Found: {columns}")

    # Resolve active treasury download folder from settings (storage_root / downloader_folder)
    from services.common import load_runtime_settings, resolve_user_treasury_dir, _sanitize_folder_token
    g_data = load_runtime_settings()
    username = g_data.get("username", "user") or "user"
    treasury_name = g_data.get("current_treasury", "Bhopal") or "Bhopal"
    clean_username = _sanitize_folder_token(username, default="user", allow_hyphen=False)
    base_download_dir = resolve_user_treasury_dir(g_data, username=username, treasury_name=treasury_name, create=False)

    if progress_callback:
        progress_callback(15, "Grouping voucher records...")

    # Clean amount and account for strict grouping
    temp_df = df.copy()
    temp_df["_acc_clean"] = temp_df[acc_col].astype(str).str.strip()

    def clean_amount(val):
        try:
            c_amt = str(val).replace("₹", "").replace(",", "").strip()
            if c_amt.endswith(".0"): c_amt = c_amt[:-2]
            return c_amt
        except Exception:
            return str(val).strip()

    temp_df["_amt_clean"] = temp_df[amt_col].apply(clean_amount)

    grouped = temp_df.groupby(["_acc_clean", "_amt_clean"])
    total_groups = len(grouped)
    valid_groups = [(acc_amt, grp) for acc_amt, grp in grouped if len(grp) >= 2]
    total_valid = len(valid_groups)
    scanned_groups = total_valid
    matches = []

    # Pre-index available downloaded voucher directories (storage_root first, legacy Desktop read-only fallback)
    candidate_roots = [base_download_dir, os.path.join(base_download_dir, "Vouchers")]
    try:
        from desktop_helper import get_all_desktop_dirs
        for d in get_all_desktop_dirs():
            legacy_tr = os.path.join(d, "TI Studio", clean_username, treasury_name)
            candidate_roots.append(legacy_tr)
            candidate_roots.append(os.path.join(legacy_tr, "Vouchers"))
    except Exception:
        pass
    seen_root = set()
    existing_dirs = []
    for root_dir in candidate_roots:
        norm_r = os.path.normcase(os.path.abspath(root_dir))
        if norm_r in seen_root:
            continue
        seen_root.add(norm_r)
        if os.path.exists(root_dir) and os.path.isdir(root_dir):
            for dname in os.listdir(root_dir):
                full_d = os.path.join(root_dir, dname)
                if os.path.isdir(full_d):
                    existing_dirs.append((dname, full_d))

    completed_count = 0
    progress_lock = threading.Lock()

    from concurrent.futures import ThreadPoolExecutor, as_completed

    if max_workers <= 1 or total_valid <= 1:
        # Sequential Execution
        for acc_amt, group in valid_groups:
            if stop_event and stop_event.is_set():
                print("Duplicate detection stopped by user (ESC).")
                break
            completed_count += 1
            if progress_callback and total_valid > 0:
                pct = 15 + int((completed_count / total_valid) * 75)
                progress_callback(pct, f"Scanning group {completed_count}/{total_valid} (Account: {acc_amt[0]})...")
            res = _process_group_worker(acc_amt, group, sr_col, vch_col, existing_dirs)
            if res:
                matches.extend(res)
    else:
        # Thread-Isolated Parallel Execution
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_group = {
                executor.submit(_process_group_worker, acc_amt, group, sr_col, vch_col, existing_dirs): acc_amt
                for acc_amt, group in valid_groups
            }
            for future in as_completed(future_to_group):
                if stop_event and stop_event.is_set():
                    print("Duplicate detection stopped by user (ESC). Cancelling workers...")
                    try:
                        executor.shutdown(wait=False, cancel_futures=True)
                    except Exception:
                        pass
                    break
                acc_amt = future_to_group[future]
                with progress_lock:
                    completed_count += 1
                    if progress_callback and total_valid > 0:
                        pct = 15 + int((completed_count / total_valid) * 75)
                        progress_callback(pct, f"Parallel scanning group {completed_count}/{total_valid} (Account: {acc_amt[0]})...")
                try:
                    res = future.result()
                    if res:
                        matches.extend(res)
                except Exception as e:
                    print(f"Error in parallel worker for group {acc_amt}: {e}")

    # Generate Report File
    os.makedirs(base_download_dir, exist_ok=True)
    report_path = os.path.join(base_download_dir, "Duplicate_Detection_Report.txt")

    # Separate matches: Primary = SHA-256 Hash Match, Secondary = Page-by-Page Match
    primary_matches = []
    secondary_matches = []
    for m in matches:
        mt = m.get("match_type", "").lower()
        if "sha-256" in mt or "hash match" in mt:
            primary_matches.append(m)
        else:
            secondary_matches.append(m)

    def _parse_amount(val):
        try:
            return float(str(val).replace("₹", "").replace(",", "").strip())
        except Exception:
            return 0.0

    def _get_match_rank(m):
        mt = m.get("match_type", "").lower()
        if "sha-256" in mt or "hash match" in mt:
            return 1
        elif "page text" in mt:
            return 2
        elif "visual page" in mt:
            return 3
        return 4

    def _is_mptc_match(m):
        f1 = str(m.get("file_1", "")).lower()
        f2 = str(m.get("file_2", "")).lower()
        return f1.startswith("show_mptc") or f2.startswith("show_mptc") or "mptc" in f1 or "mptc" in f2

    # Primary matches: Non-MPTC file matches first (High Priority), MPTC matches on the lower side
    primary_matches.sort(key=lambda m: (_is_mptc_match(m), -_parse_amount(m["amount"])))
    secondary_matches.sort(key=lambda m: (-_parse_amount(m["amount"]), _get_match_rank(m)))

    primary_groups = set()
    for m in primary_matches:
        primary_groups.add((m["account"], m["amount"]))
    primary_groups_count = len(primary_groups)

    now_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    report_lines = [
        "════════════════════════════════════════════════════════════════",
        "                DUPLICATE VOUCHER DETECTION REPORT              ",
        "════════════════════════════════════════════════════════════════",
        f"Generated : {now_str}",
        f"Auditor   : {username}",
        f"Treasury  : {treasury_name}",
        f"Folder    : {base_download_dir}",
        "════════════════════════════════════════════════════════════════\n",
    ]

    def _append_match_group(match_list, section_title):
        if not match_list:
            return
        report_lines.append(f"{section_title}: {len(match_list)} match(es) found\n")
        current_group_key = None
        group_idx = 0
        for m in match_list:
            g_key = (m["account"], m["amount"])
            if g_key != current_group_key:
                current_group_key = g_key
                group_idx += 1
                report_lines.append(f"----------------------------------------------------------------")
                report_lines.append(f"Group {group_idx}: Account {m['account']} | Amount ₹{m['amount']}")
                report_lines.append(f"----------------------------------------------------------------")

            report_lines.append(f"  Match Type   : {m['match_type']}")
            if m['file_1'] == m['file_2']:
                report_lines.append(f"  File Name    : {m['file_1']}")
            else:
                report_lines.append(f"  File 1       : {m['file_1']}")
                report_lines.append(f"  File 2       : {m['file_2']}")
            report_lines.append(f"  File Size    : {m['file_size']:,} bytes")
            if m['sha256'] != "N/A":
                report_lines.append(f"  SHA-256 Hash : {m['sha256']}")
            report_lines.append(f"  Voucher A    : {m['voucher_1']} (SrNo: {m['sr_no_1']})")
            report_lines.append(f"  Voucher B    : {m['voucher_2']} (SrNo: {m['sr_no_2']})\n")

    if matches:
        if primary_matches:
            _append_match_group(primary_matches, "🚨 PRIMARY HIGHLY POTENTIAL RED FLAGS (Exact SHA-256 Hash Matches)")
        if secondary_matches:
            report_lines.append("\n" + "═" * 64)
            _append_match_group(secondary_matches, "📋 SECONDARY MATCHES (Page-by-Page Visual & Text Matches)")
    else:
        report_lines.append("✅ NO DUPLICATE VOUCHER FILES DETECTED.\n")

    report_lines.extend([
        "════════════════════════════════════════════════════════════════",
        "                            SUMMARY                             ",
        "════════════════════════════════════════════════════════════════",
        f"Total Flag 4 Groups Scanned : {total_groups}",
        f"Groups with Downloaded Vch  : {scanned_groups}",
        f"Duplicate Matches Found     : {len(matches)}",
        "════════════════════════════════════════════════════════════════\n"
    ])

    with open(report_path, "w", encoding="utf-8") as rf:
        rf.write("\n".join(report_lines))

    # Clear memory cache after run
    with _CACHE_LOCK:
        _FILE_PAGES_CACHE.clear()

    if progress_callback:
        progress_callback(100, "Duplicate detection complete.")

    return {
        "matches": matches,
        "report_path": report_path,
        "summary": {
            "total_groups": total_groups,
            "scanned_groups": scanned_groups,
            "duplicate_matches": len(matches),
            "primary_groups_count": primary_groups_count
        }
    }
