"""Read a CV and fill the profile from it.

One job: people should not retype their CV into a config file. Point at the file, the
rest is extracted. What cannot be read stays empty and is reported, never guessed.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .config import Profile

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]{2,}")
PHONE = re.compile(r"(?:\+?62|0)\s?8[\d\s-]{7,14}\d")
LINKEDIN = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w-]+", re.I)
GITHUB = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[\w-]+", re.I)
SITE = re.compile(r"https?://[\w.-]+\.[a-z]{2,}(?:/[\w./-]*)?", re.I)
GPA = re.compile(r"(?:ipk|gpa)\s*[:=]?\s*(\d[.,]\d{1,2})", re.I)
YEARS = re.compile(r"(\d{1,2}(?:[.,]\d)?)\s*(?:tahun|years?)\s*(?:pengalaman|experience)?", re.I)
RANGE = re.compile(r"(20\d{2})\s*(?:-|–|sampai|s/d|to)\s*(20\d{2}|sekarang|now|present)", re.I)

BAD_NAME_LINES = {
    "curriculum vitae",
    "curriculum vitae (cv)",
    "daftar riwayat hidup",
    "resume",
    "biodata",
    "data pribadi",
    "profile",
    "profil",
}

CITIES = (
    "jakarta", "bandung", "surabaya", "yogyakarta", "semarang", "medan", "makassar",
    "palembang", "denpasar", "malang", "bogor", "depok", "tangerang", "bekasi", "solo",
    "surakarta", "balikpapan", "samarinda", "pontianak", "manado", "padang", "pekanbaru",
    "banda aceh", "cirebon", "serang", "batam", "cimahi", "sleman", "bantul",
)  # fmt: skip

SKILLS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("python", ("python",)),
    ("java", ("java", "spring boot", "springboot")),
    ("javascript", ("javascript", "es6")),
    ("typescript", ("typescript",)),
    ("php", ("php",)),
    ("golang", ("golang", "go lang")),
    ("c#", ("c#", ".net", "dotnet")),
    ("ruby", ("ruby", "rails")),
    ("kotlin", ("kotlin",)),
    ("dart", ("dart",)),
    ("sql", ("sql",)),
    ("mysql", ("mysql",)),
    ("postgresql", ("postgres", "postgresql")),
    ("mongodb", ("mongo",)),
    ("redis", ("redis",)),
    ("elasticsearch", ("elasticsearch", "elastic search")),
    ("kafka", ("kafka",)),
    ("rabbitmq", ("rabbitmq",)),
    ("docker", ("docker",)),
    ("kubernetes", ("kubernetes", "k8s")),
    ("git", ("git", "github", "gitlab")),
    ("linux", ("linux", "ubuntu", "debian")),
    ("aws", ("aws", "amazon web services")),
    ("gcp", ("gcp", "google cloud")),
    ("azure", ("azure",)),
    ("terraform", ("terraform",)),
    ("ansible", ("ansible",)),
    ("ci/cd", ("ci/cd", "cicd", "continuous integration")),
    ("jenkins", ("jenkins",)),
    ("github actions", ("github actions",)),
    ("react", ("react", "react.js", "reactjs")),
    ("next.js", ("next.js", "nextjs")),
    ("vue", ("vue", "vue.js", "vuejs")),
    ("angular", ("angular",)),
    ("node.js", ("node.js", "nodejs")),
    ("express", ("express.js", "expressjs")),
    ("laravel", ("laravel",)),
    ("django", ("django",)),
    ("flask", ("flask",)),
    ("fastapi", ("fastapi",)),
    ("flutter", ("flutter",)),
    ("react native", ("react native",)),
    ("tensorflow", ("tensorflow",)),
    ("pytorch", ("pytorch",)),
    ("scikit-learn", ("scikit", "sklearn")),
    ("pandas", ("pandas",)),
    ("numpy", ("numpy",)),
    ("tableau", ("tableau",)),
    ("power bi", ("power bi", "powerbi")),
    ("looker", ("looker",)),
    ("excel", ("excel",)),
    ("figma", ("figma",)),
    ("photoshop", ("photoshop",)),
    ("illustrator", ("illustrator",)),
    ("seo", ("seo",)),
    ("google analytics", ("google analytics",)),
    ("rest api", ("rest api", "restful")),
    ("graphql", ("graphql",)),
    ("microservices", ("microservice",)),
    ("unit testing", ("unit test", "unit testing")),
    ("pytest", ("pytest",)),
    ("selenium", ("selenium",)),
    ("playwright", ("playwright",)),
)

ROLES = (
    "backend engineer", "backend developer", "frontend engineer", "frontend developer",
    "full stack developer", "fullstack developer", "data analyst", "data scientist",
    "data engineer", "machine learning engineer", "devops engineer", "site reliability",
    "mobile developer", "android developer", "ios developer", "ui/ux designer",
    "product manager", "qa engineer", "quality assurance", "system administrator",
    "network engineer", "security engineer", "business analyst", "content writer",
    "graphic designer", "accountant", "financial analyst", "human resource",
    "software engineer", "web developer",
)  # fmt: skip

EDU: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("S3", ("s3", "doktor", "phd", "doctorate")),
    ("S2", ("s2", "magister", "master", "mba", "msc")),
    ("S1", ("s1", "sarjana", "bachelor", "undergraduate")),
    ("D4", ("d4", "diploma 4", "diploma iv")),
    ("D3", ("d3", "diploma 3", "diploma iii")),
    ("SMA", ("sma", "smk", "high school", "senior high")),
)


@dataclass
class CvResult:
    """What the CV gave us, and what it did not."""

    fields: dict[str, object] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    source: str = ""
    confidence: dict[str, float] = field(default_factory=dict)
    method: str = "text"

    def summary(self) -> str:
        total = len(self.fields) + len(self.missing)
        return f"{len(self.fields)} of {total} fields read"

    def low_confidence(self, threshold: float = 0.75) -> list[str]:
        return [key for key, value in self.confidence.items() if value < threshold]


class CvError(RuntimeError):
    pass


def docx_text(path: Path) -> str:
    """Word document text without adding a dependency."""
    import xml.etree.ElementTree as ET
    import zipfile

    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("word/document.xml")
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise CvError(f"cannot read docx: {exc}") from exc
    root = ET.fromstring(xml)
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    lines: list[str] = []
    for paragraph in root.iter(f"{namespace}p"):
        parts = [node.text or "" for node in paragraph.iter(f"{namespace}t")]
        line = "".join(parts).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def linkedin_export_text(path: Path) -> str:
    """LinkedIn data export zip: a few CSV files that already read like a CV."""
    import csv
    import io
    import zipfile

    wanted = (
        "Profile.csv",
        "Positions.csv",
        "Education.csv",
        "Skills.csv",
        "Email Addresses.csv",
        "PhoneNumbers.csv",
        "Email_Addresses.csv",
    )
    lines: list[str] = []
    try:
        with zipfile.ZipFile(path) as archive:
            names = {name.rsplit("/", 1)[-1]: name for name in archive.namelist()}
            for base in wanted:
                key = next((name for name in names if name.lower() == base.lower()), "")
                if not key:
                    continue
                raw = archive.read(names[key]).decode("utf-8", errors="ignore")
                reader = csv.reader(io.StringIO(raw))
                rows = [row for row in reader if any(cell.strip() for cell in row)]
                if not rows:
                    continue
                if base.startswith("Skills"):
                    lines.append("Skills: " + ", ".join(row[0] for row in rows[1:] if row))
                    continue
                for row in rows[:30]:
                    lines.append(" | ".join(cell.strip() for cell in row if cell.strip()))
    except (OSError, zipfile.BadZipFile) as exc:
        raise CvError(f"cannot read LinkedIn export: {exc}") from exc
    return "\n".join(lines)


def ocr_pdf(path: Path) -> str:
    """Render pages and read them with tesseract. Empty when the tools are missing."""
    binary = shutil.which("tesseract")
    render = shutil.which("pdftoppm")
    if not binary or not render:
        return ""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="lamarin-ocr-") as folder:
        try:
            subprocess.run(
                [render, "-r", "200", "-png", "-f", "1", "-l", "3", str(path), f"{folder}/page"],
                capture_output=True,
                timeout=90,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        pages = sorted(Path(folder).glob("page*.png"))
        chunks: list[str] = []
        for image in pages:
            try:
                result = subprocess.run(
                    [binary, str(image), "stdout", "--psm", "6", "-l", "eng+ind"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                if result.returncode != 0:
                    # the Indonesian pack is often not installed
                    result = subprocess.run(
                        [binary, str(image), "stdout", "--psm", "6"],
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
            except (OSError, subprocess.SubprocessError):
                continue
            chunks.append(result.stdout)
        return "\n".join(chunks)


def extract_text(path: Path) -> str:
    """Text out of PDF, docx, LinkedIn export or plain text. Scans go through OCR."""
    if not path.exists():
        raise CvError(f"file not found: {path}")
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md"):
        return path.read_text(encoding="utf-8", errors="ignore")
    if suffix == ".docx":
        return docx_text(path)
    if suffix == ".doc":
        raise CvError("old .doc is not supported. Save it as .docx: libreoffice --convert-to docx")
    if suffix == ".zip":
        return linkedin_export_text(path)
    if suffix in (".png", ".jpg", ".jpeg"):
        binary = shutil.which("tesseract")
        if not binary:
            raise CvError("image CV needs tesseract: sudo apt install tesseract-ocr")
        result = subprocess.run(
            [binary, str(path), "stdout", "--psm", "6"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        return result.stdout
    if suffix != ".pdf":
        raise CvError(
            f"{suffix or 'no extension'} is not supported, use PDF, DOCX or a LinkedIn zip"
        )
    text = ""
    if shutil.which("pdftotext"):
        result = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            text = result.stdout
    if len(text.strip()) < 80:
        try:  # no poppler on this machine, try pymupdf
            import fitz  # type: ignore[import-not-found]

            with fitz.open(path) as doc:
                text = "\n".join(page.get_text() for page in doc)
        except ImportError:
            pass
    if len(text.strip()) < 80:
        scanned = ocr_pdf(path)
        if scanned.strip():
            return scanned
        if not text.strip():
            raise CvError(
                "no text in this PDF and OCR found nothing. Install tesseract: apt install tesseract-ocr poppler-utils"
            )
    return text


def clean_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def find_name(lines: list[str]) -> str:
    for line in lines[:12]:
        low = line.lower().strip(" :|-")
        if low in BAD_NAME_LINES or len(line) > 48 or any(ch.isdigit() for ch in line):
            continue
        if "@" in line or "http" in low:
            continue
        words = line.split()
        if 2 <= len(words) <= 4 and all(w[0].isupper() for w in words if w[:1].isalpha()):
            return " ".join(words)
    return ""


def find_phone(text: str) -> str:
    match = PHONE.search(text.replace("\u00a0", " "))
    if not match:
        return ""
    digits = re.sub(r"\D", "", match.group(0))
    if digits.startswith("0"):
        digits = "62" + digits[1:]
    elif digits.startswith("8"):
        digits = "62" + digits
    return digits


def find_years(text: str) -> float:
    explicit = YEARS.search(text)
    if explicit:
        return round(float(explicit.group(1).replace(",", ".")), 1)
    years = [int(y) for pair in RANGE.findall(text) for y in pair if y.isdigit()]
    if not years:
        return 0.0
    gap = datetime.now(UTC).year - min(years)
    return float(max(0, min(40, gap)))


def find_city(text: str) -> str:
    low = text.lower()
    for label in ("domisili", "alamat", "lokasi", "location", "address", "city"):
        for line in low.splitlines():
            if label in line:
                for city in CITIES:
                    if city in line:
                        return city.title()
    for city in CITIES:
        if re.search(rf"\b{re.escape(city)}\b", low):
            return city.title()
    return ""


def find_skills(text: str) -> list[str]:
    low = text.lower()
    return [name for name, aliases in SKILLS if any(alias in low for alias in aliases)]


def find_roles(text: str) -> list[str]:
    low = " ".join(text.lower().split())
    return [name for name in ROLES if name in low][:4]


def find_education(text: str) -> tuple[str, str, str, str]:
    """Level, major, GPA, graduation year."""
    low = text.lower()
    level = ""
    for name, aliases in EDU:
        if any(re.search(rf"\b{re.escape(a)}\b", low) for a in aliases):
            level = name
            break
    major = ""
    found_major = re.search(
        r"(?:jurusan|program studi|major|prodi)\s*[:=-]?\s*([A-Za-z .&/-]{3,40})", text, re.I
    )
    if found_major:
        major = found_major.group(1).strip(" .-")
    if not major:
        # "S1 Informatika, Universitas Contoh" tanpa label
        after_degree = re.search(
            r"\b(?:s1|s2|s3|d3|d4)\b[\s,:.-]+([A-Za-z .&/-]{3,40})", text, re.I
        )
        if after_degree:
            major = re.split(
                r"universitas|institut|politeknik|university|college|sekolah tinggi",
                after_degree.group(1),
                maxsplit=1,
                flags=re.I,
            )[0].strip(" .,-")
    gpa = ""
    found_gpa = GPA.search(text)
    if found_gpa:
        gpa = found_gpa.group(1).replace(",", ".")
    grad_year = ""
    found_year = re.search(r"(?:lulus|graduated?)\D{0,10}(20\d{2})", text, re.I)
    if found_year:
        grad_year = found_year.group(1)
    return level, major, gpa, grad_year


def parse(text: str) -> CvResult:
    """Pull a profile out of CV text. Anything unsure is left empty."""
    lines = clean_lines(text)
    email = EMAIL.search(text)
    name = find_name(lines)
    phone = find_phone(text)
    city = find_city(text)
    skills = find_skills(text)
    roles = find_roles(text)
    years = find_years(text)
    level, major, gpa, grad_year = find_education(text)
    linkedin = LINKEDIN.search(text)
    github = GITHUB.search(text)
    others = [
        url
        for url in SITE.findall(text)
        if "linkedin" not in url.lower() and "github" not in url.lower()
    ]

    fields: dict[str, object] = {}
    confidence: dict[str, float] = {}
    if name:
        fields["name"] = name
        confidence["name"] = 0.85
        parts = name.split()
        fields["first_name"] = parts[0]
        if len(parts) > 1:
            fields["last_name"] = " ".join(parts[1:])
    if email:
        fields["email"] = email.group(0)
        confidence["email"] = 0.99
    if phone:
        fields["phone"] = phone
        confidence["phone"] = 0.95
    if city:
        fields["city"] = city
        fields["locations"] = [city]
        confidence["city"] = 0.75
        confidence["locations"] = 0.75
    if skills:
        fields["skills"] = skills
        confidence["skills"] = 0.85
    if roles:
        fields["roles"] = roles
        fields["headline"] = roles[0]
        confidence["roles"] = 0.7
        confidence["headline"] = 0.7
    if years:
        fields["years"] = years
        fields["seniority"] = "junior" if years < 2 else "mid" if years < 5 else "senior"
        confidence["years"] = 0.85 if YEARS.search(text) else 0.55
        confidence["seniority"] = confidence["years"]
    if level:
        fields["education"] = level
        confidence["education"] = 0.8
    if major:
        fields["major"] = major
        confidence["major"] = 0.72
    if gpa:
        fields["gpa"] = gpa
        confidence["gpa"] = 0.9
    if grad_year:
        fields["grad_year"] = grad_year
        confidence["grad_year"] = 0.85
    if linkedin:
        fields["linkedin"] = linkedin.group(0)
        confidence["linkedin"] = 0.9
    if github:
        fields["github"] = github.group(0)
        confidence["github"] = 0.9
    if others:
        fields["portfolio"] = others[0]
        confidence["portfolio"] = 0.8

    required = ("name", "email", "phone", "skills")
    missing = [key for key in required if key not in fields]
    return CvResult(fields=fields, missing=missing, confidence=confidence)


def apply_profile(profile: Profile, result: CvResult, overwrite: bool = False) -> list[str]:
    """Copy the extraction into the profile. Existing values survive unless overwrite."""
    filled: list[str] = []
    for key, value in result.fields.items():
        if not hasattr(profile, key):
            continue
        current = getattr(profile, key)
        if not overwrite and current not in ("", [], {}, 0, 0.0, None):
            continue
        setattr(profile, key, value)
        filled.append(key)
    if "years" in result.fields:
        years = float(str(result.fields["years"]))
        profile.seniority = "junior" if years < 2 else "mid" if years < 5 else "senior"
        if "seniority" not in filled:
            filled.append("seniority")
    return filled


def find_cv(start: list[Path] | None = None) -> Path | None:
    """Look for something that looks like a CV in the folders people actually use."""
    candidates: list[Path] = []
    suffixes = (".pdf", ".docx", ".zip", ".txt", ".md")
    for folder in start or [
        Path.cwd(),
        Path.home() / "Downloads",
        Path.home() / "Documents",
        Path.home() / "Desktop",
        Path.home() / "Unduhan",
    ]:
        if not folder.is_dir():
            continue
        for suffix in suffixes:
            for path in sorted(folder.glob(f"*{suffix}")):
                low = path.name.lower()
                if any(
                    word in low
                    for word in (
                        "cv",
                        "resume",
                        "riwayat",
                        "curriculum",
                        "lamaran",
                        "basic-linkedin",
                    )
                ):
                    candidates.append(path)
    return candidates[0] if candidates else None
