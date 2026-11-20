"""Comprehensive student profile retrieval via the ``jbxxapp`` xsfw service.

The flow:

1. Authenticate via :class:`SKDLoginClient` (CAS).
2. Visit ``egate-new`` ``simJump`` to launch the service — generates the
   ``gid_`` token, follows the CAS chain, and lands on
   ``jbxxapp/index.do`` with the legacy-egate session bootstrapped.
3. POST ``modules/jbxx.do`` with ``*json=1`` to refresh the per-app
   ``_WEU`` cookie.
4. Hit data endpoints across two modules:
     * ``modules/jbxx/cxxsjbxx.do`` — basic info (~150 fields)
     * ``modules/jbxx/txxsjtxx.do`` — family members
     * ``modules/dxcj/txxxjl.do`` — education history
     * ``modules/dxcj/txshjl.do`` — social experience
     * ``modules/dxcj/txkscj.do`` — exam scores (e.g. 高考)
5. Optionally fetch the student photo via ``emapcomponent``.

Field-name policy: the server returns Chinese-pinyin acronym fields.
:class:`StudentProfile` and friends expose **English-named** convenience
attributes for the well-known ones; **every** untouched field is also
preserved verbatim under ``raw_*`` so callers always have access to the
full server response — even fields this library does not yet know about.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ._constants import (
    EMAP_PHOTO_META_URL_TEMPLATE,
    JBXXAPP_BASIC_INFO_URL,
    JBXXAPP_DXCJ_INIT_URL,
    JBXXAPP_EDUCATION_HISTORY_URL,
    JBXXAPP_EXAM_SCORES_URL,
    JBXXAPP_FAMILY_INFO_URL,
    JBXXAPP_INIT_URL,
    JBXXAPP_ITEM_NAME,
    JBXXAPP_ITEM_WID,
    JBXXAPP_SOCIAL_HISTORY_URL,
    LEGACY_EGATE_HOST,
)
from ._xsfw import bootstrap_xsfw_app, build_simjump_url, xhr_headers

if TYPE_CHECKING:
    from skd_login.core import SKDLoginClient, ThreadSafeClient

ClientLike = "SKDLoginClient | ThreadSafeClient"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _s(row: dict, key: str) -> str | None:
    """Return non-empty string at ``row[key]``, else ``None``."""
    v = row.get(key)
    if isinstance(v, str) and v.strip():
        return v
    if v is not None and not isinstance(v, str):
        return str(v)
    return None


def _num(row: dict, key: str) -> float | str | None:
    """Return numeric value at ``row[key]`` if present, else ``None``."""
    v = row.get(key)
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return s


# ---------------------------------------------------------------------------
# Sub-records
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FamilyMember:
    """One row from ``txxsjtxx`` (家庭成员)."""

    name: str                       # XM
    relation: str                   # JTGXDM_DISPLAY (父亲/母亲/...)
    gender: str | None              # XBDM_DISPLAY
    id_card: str | None             # SFZJH
    birth_date: str | None          # CSRQ
    political_status: str | None    # ZZMMDM_DISPLAY
    nationality: str | None         # MZDM_DISPLAY
    health_status: str | None       # JKZKDM_DISPLAY
    marital_status: str | None      # HYZKDM_DISPLAY
    phone: str | None               # LXDH
    work_unit: str | None           # GZDW
    work_unit_address: str | None   # DWDZ
    work_unit_zip: str | None       # DWYB
    position: str | None            # ZW
    annual_income: str | None       # PJYSR
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "FamilyMember":
        return cls(
            name=row.get("XM", ""),
            relation=row.get("JTGXDM_DISPLAY", ""),
            gender=_s(row, "XBDM_DISPLAY"),
            id_card=_s(row, "SFZJH"),
            birth_date=_s(row, "CSRQ"),
            political_status=_s(row, "ZZMMDM_DISPLAY"),
            nationality=_s(row, "MZDM_DISPLAY"),
            health_status=_s(row, "JKZKDM_DISPLAY"),
            marital_status=_s(row, "HYZKDM_DISPLAY"),
            phone=_s(row, "LXDH"),
            work_unit=_s(row, "GZDW"),
            work_unit_address=_s(row, "DWDZ"),
            work_unit_zip=_s(row, "DWYB"),
            position=_s(row, "ZW"),
            annual_income=_s(row, "PJYSR"),
            raw=row,
        )


@dataclass(frozen=True)
class EducationEntry:
    """One row from ``dxcj/txxxjl`` (学习经历 — 小学/初中/高中/...)."""

    start_date: str | None      # KSRQ — 开始日期
    end_date: str | None        # JSRQ — 结束日期
    institution: str | None     # DQJDWMC — 在何地何时单位 (school name)
    education_level: str | None # XLCC — 学历层次
    witness: str | None         # ZMR — 证明人
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "EducationEntry":
        return cls(
            start_date=_s(row, "KSRQ"),
            end_date=_s(row, "JSRQ"),
            institution=_s(row, "DQJDWMC"),
            education_level=_s(row, "XLCC"),
            witness=_s(row, "ZMR"),
            raw=row,
        )


@dataclass(frozen=True)
class SocialExperience:
    """One row from ``dxcj/txshjl`` (社会经历)."""

    start_date: str | None      # KSRQ
    end_date: str | None        # JSRQ
    organization: str | None    # DQJDWMC — 在何地何时单位任职
    position: str | None        # ZWMC — 任何职务
    witness: str | None         # ZMR
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "SocialExperience":
        return cls(
            start_date=_s(row, "KSRQ"),
            end_date=_s(row, "JSRQ"),
            organization=_s(row, "DQJDWMC"),
            position=_s(row, "ZWMC"),
            witness=_s(row, "ZMR"),
            raw=row,
        )


@dataclass(frozen=True)
class ExamScoreEntry:
    """One row from ``dxcj/txkscj`` (考试成绩 — typically 高考逐科记录)."""

    subject: str | None         # KM — 科目
    score: float | str | None   # CJ — 成绩 (double)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "ExamScoreEntry":
        return cls(
            subject=_s(row, "KM"),
            score=_num(row, "CJ"),
            raw=row,
        )


# ---------------------------------------------------------------------------
# Main profile dataclass
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StudentProfile:
    """Comprehensive student profile.

    Curated English-named attributes cover every well-known field exposed
    by ``cxxsjbxx`` and the related modules (~70+ named fields).  Every
    untouched server field — including ones this library does not yet know
    — is preserved verbatim under :attr:`raw_basic`, :attr:`raw_family`,
    :attr:`raw_education`, :attr:`raw_social`, :attr:`raw_exam`.

    All convenience attributes default to ``None`` when the server
    returned no value for that field.
    """

    # --- Identity / personal ---
    name: str
    name_pinyin: str | None
    former_name: str | None             # CYM (曾用名)
    student_id: str
    gender: str | None                  # XBDM_DISPLAY
    birth_date: str | None              # CSRQ
    birthplace: str | None              # CSDDM_DISPLAY
    nationality: str | None             # MZDM_DISPLAY (民族)
    country: str | None                 # GJDQDM_DISPLAY
    overseas_compatriot_type: str | None  # GATQDM_DISPLAY (港澳台侨)
    political_status: str | None        # ZZMMDM_DISPLAY
    party_join_date: str | None         # RDSJ
    religion: str | None                # XYZJDM_DISPLAY
    marital_status: str | None          # HYZKDM_DISPLAY

    # --- Identity documents ---
    id_card: str | None                 # SFZJH
    id_card_type: str | None            # SFZJLXDM_DISPLAY

    # --- Physical ---
    height: str | None                  # SG (e.g. "185")
    weight: float | str | None          # TZ (e.g. 65.0)
    blood_type: str | None              # XXDM_DISPLAY
    health_status: str | None           # JKZKDM_DISPLAY
    medical_history: str | None         # BS (病史)

    # --- Academic ---
    student_type: str | None            # XSLBDM_DISPLAY (本科生/...)
    training_level: str | None          # PYCCDM_DISPLAY
    training_method: str | None         # PYFSDM_DISPLAY
    enrollment_status: str | None       # XJZTDM_DISPLAY
    enrollment_year: str | None         # RXNY
    enrollment_method: str | None       # RXFSDM_DISPLAY
    enrollment_season: str | None       # RXJJDM
    enrollment_prev_unit: str | None    # RXQDW
    grade_year: str | None              # XZNJ
    duration_years: str | None          # XZ
    expected_graduation: str | None     # YJBYRQ
    actual_graduation: str | None       # SJBYRQ
    thesis_defense_date: str | None     # LWDBRQ
    college: str | None                 # DWDM_DISPLAY
    major: str | None                   # ZYDM_DISPLAY
    student_class: str | None           # BJDM_DISPLAY
    campus: str | None                  # XQDM_DISPLAY
    residence_college: str | None       # SYDM_DISPLAY (上道书院)

    # --- Mentors / counselors ---
    advisor: str | None                 # DSXM
    advisor_group: str | None           # DSZMC
    advisor_main_id: str | None         # DSZZGH
    advisor_alt_id: str | None          # DSZGH
    counselor_ids: str | None           # NJLSZGH
    counselor_names: str | None         # NJLSXM
    education_advisor: str | None       # DZ_JYPYLS_DISPLAY

    # --- Contact ---
    phone: str | None                   # SJH
    phone_alt: str | None               # LXDH
    email: str | None                   # DZXX
    qq: str | None                      # QQH
    wechat: str | None                  # WXH

    # --- Address ---
    hometown: str | None                # JG_DISPLAY (籍贯)
    household_residence: str | None     # HKSZD
    household_type: str | None          # HKLB_DISPLAY
    home_address: str | None            # JTDZ
    home_district: str | None           # JTDZQH_DISPLAY
    home_zip: str | None                # JTYB
    home_phone: str | None              # JTDH
    family_type: str | None             # JTLX_DISPLAY
    family_situation: str | None        # JTQK_DISPLAY
    dorm_address: str | None            # ZSDZ
    school_contact_address: str | None  # ZXTXDZ
    school_zip: str | None              # ZXYZBM

    # --- Banking / cards ---
    bank_name: str | None               # KKYH
    bank_account: str | None            # YHZH
    campus_card: str | None             # YKTKH

    # --- Entrance / 高考 ---
    exam_id: str | None                 # KSH (考生号)
    exam_type: str | None               # KSLBDM_DISPLAY
    exam_subject_1_score: float | str | None  # KM1FS
    exam_subject_2_score: float | str | None  # KM2FS
    exam_subject_3_score: float | str | None  # KM3FS
    exam_subject_4_score: float | str | None  # KM4FS
    exam_total_score: float | str | None      # GKZF
    bonus_category: str | None          # CCQJ_DISPLAY (e.g. 校园开放日)
    bonus_code: str | None              # CCQJ

    # --- Photo ---
    photo_id: str | None                # XSZP
    photo_bytes: bytes | None

    # --- Sub-collections ---
    family_members: tuple[FamilyMember, ...] = ()
    education_history: tuple[EducationEntry, ...] = ()
    social_experience: tuple[SocialExperience, ...] = ()
    exam_scores: tuple[ExamScoreEntry, ...] = ()

    # --- Raw payloads (full server response, untouched) ---
    raw_basic: dict[str, Any] = field(default_factory=dict)
    raw_family: list[dict[str, Any]] = field(default_factory=list)
    raw_education: list[dict[str, Any]] = field(default_factory=list)
    raw_social: list[dict[str, Any]] = field(default_factory=list)
    raw_exam: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_payloads(
        cls,
        basic: dict[str, Any],
        family: list[dict[str, Any]] | None = None,
        education: list[dict[str, Any]] | None = None,
        social: list[dict[str, Any]] | None = None,
        exam: list[dict[str, Any]] | None = None,
        photo_bytes: bytes | None = None,
    ) -> "StudentProfile":
        family = family or []
        education = education or []
        social = social or []
        exam = exam or []
        return cls(
            # Identity / personal
            name=basic.get("XM", ""),
            name_pinyin=_s(basic, "XMPY"),
            former_name=_s(basic, "CYM"),
            student_id=basic.get("XSBH", ""),
            gender=_s(basic, "XBDM_DISPLAY"),
            birth_date=_s(basic, "CSRQ"),
            birthplace=_s(basic, "CSDDM_DISPLAY"),
            nationality=_s(basic, "MZDM_DISPLAY"),
            country=_s(basic, "GJDQDM_DISPLAY"),
            overseas_compatriot_type=_s(basic, "GATQDM_DISPLAY"),
            political_status=_s(basic, "ZZMMDM_DISPLAY"),
            party_join_date=_s(basic, "RDSJ"),
            religion=_s(basic, "XYZJDM_DISPLAY"),
            marital_status=_s(basic, "HYZKDM_DISPLAY"),
            # Documents
            id_card=_s(basic, "SFZJH"),
            id_card_type=_s(basic, "SFZJLXDM_DISPLAY"),
            # Physical
            height=_s(basic, "SG"),
            weight=_num(basic, "TZ"),
            blood_type=_s(basic, "XXDM_DISPLAY"),
            health_status=_s(basic, "JKZKDM_DISPLAY"),
            medical_history=_s(basic, "BS"),
            # Academic
            student_type=_s(basic, "XSLBDM_DISPLAY"),
            training_level=_s(basic, "PYCCDM_DISPLAY"),
            training_method=_s(basic, "PYFSDM_DISPLAY"),
            enrollment_status=_s(basic, "XJZTDM_DISPLAY"),
            enrollment_year=_s(basic, "RXNY"),
            enrollment_method=_s(basic, "RXFSDM_DISPLAY"),
            enrollment_season=_s(basic, "RXJJDM"),
            enrollment_prev_unit=_s(basic, "RXQDW"),
            grade_year=_s(basic, "XZNJ"),
            duration_years=_s(basic, "XZ"),
            expected_graduation=_s(basic, "YJBYRQ"),
            actual_graduation=_s(basic, "SJBYRQ"),
            thesis_defense_date=_s(basic, "LWDBRQ"),
            college=_s(basic, "DWDM_DISPLAY"),
            major=_s(basic, "ZYDM_DISPLAY"),
            student_class=_s(basic, "BJDM_DISPLAY"),
            campus=_s(basic, "XQDM_DISPLAY"),
            residence_college=_s(basic, "SYDM_DISPLAY"),
            # Mentors
            advisor=_s(basic, "DSXM"),
            advisor_group=_s(basic, "DSZMC"),
            advisor_main_id=_s(basic, "DSZZGH"),
            advisor_alt_id=_s(basic, "DSZGH"),
            counselor_ids=_s(basic, "NJLSZGH"),
            counselor_names=_s(basic, "NJLSXM"),
            education_advisor=_s(basic, "DZ_JYPYLS_DISPLAY"),
            # Contact
            phone=_s(basic, "SJH"),
            phone_alt=_s(basic, "LXDH"),
            email=_s(basic, "DZXX"),
            qq=_s(basic, "QQH"),
            wechat=_s(basic, "WXH"),
            # Address
            hometown=_s(basic, "JG_DISPLAY"),
            household_residence=_s(basic, "HKSZD"),
            household_type=_s(basic, "HKLB_DISPLAY"),
            home_address=_s(basic, "JTDZ"),
            home_district=_s(basic, "JTDZQH_DISPLAY"),
            home_zip=_s(basic, "JTYB"),
            home_phone=_s(basic, "JTDH"),
            family_type=_s(basic, "JTLX_DISPLAY"),
            family_situation=_s(basic, "JTQK_DISPLAY"),
            dorm_address=_s(basic, "ZSDZ"),
            school_contact_address=_s(basic, "ZXTXDZ"),
            school_zip=_s(basic, "ZXYZBM"),
            # Banking
            bank_name=_s(basic, "KKYH"),
            bank_account=_s(basic, "YHZH"),
            campus_card=_s(basic, "YKTKH"),
            # Exams
            exam_id=_s(basic, "KSH"),
            exam_type=_s(basic, "KSLBDM_DISPLAY"),
            exam_subject_1_score=_num(basic, "KM1FS"),
            exam_subject_2_score=_num(basic, "KM2FS"),
            exam_subject_3_score=_num(basic, "KM3FS"),
            exam_subject_4_score=_num(basic, "KM4FS"),
            exam_total_score=_num(basic, "GKZF"),
            bonus_category=_s(basic, "CCQJ_DISPLAY"),
            bonus_code=_s(basic, "CCQJ"),
            # Photo
            photo_id=_s(basic, "XSZP"),
            photo_bytes=photo_bytes,
            # Sub-records
            family_members=tuple(FamilyMember.from_row(r) for r in family),
            education_history=tuple(EducationEntry.from_row(r) for r in education),
            social_experience=tuple(SocialExperience.from_row(r) for r in social),
            exam_scores=tuple(ExamScoreEntry.from_row(r) for r in exam),
            # Raw
            raw_basic=basic,
            raw_family=family,
            raw_education=education,
            raw_social=social,
            raw_exam=exam,
        )


# ---------------------------------------------------------------------------
# Session bootstrap
# ---------------------------------------------------------------------------

def build_jbxxapp_launch_url(
    *,
    item_wid: str = JBXXAPP_ITEM_WID,
    item_name: str = JBXXAPP_ITEM_NAME,
) -> str:
    """Construct the ``simJump`` URL used by egate-new to launch the service."""
    return build_simjump_url(item_wid, item_name)


def bootstrap_jbxxapp_session(
    client: ClientLike,
    *,
    force_relogin: bool = False,
) -> str:
    """Ensure jbxxapp session is ready; return the index.do URL with ``gid_``.

    Idempotent — safe to call multiple times.  Also primes the ``jbxx``
    module via ``*json=1``.  The ``dxcj`` module (education / social /
    exam endpoints) is initialised lazily by :func:`_init_dxcj` on first
    use.
    """
    return bootstrap_xsfw_app(
        client,
        item_wid=JBXXAPP_ITEM_WID,
        item_name=JBXXAPP_ITEM_NAME,
        expected_app="jbxxapp",
        init_url=JBXXAPP_INIT_URL,
        force_relogin=force_relogin,
    )


def _init_dxcj(client: ClientLike, referer: str) -> None:
    """Refresh per-app session for the dxcj module (education / exams)."""
    client.session.post(
        JBXXAPP_DXCJ_INIT_URL,
        headers=xhr_headers(referer, form=True),
        data="*json=1",
        timeout=client.timeout,
    )


# ---------------------------------------------------------------------------
# Data endpoints
# ---------------------------------------------------------------------------

def _post_rows(
    client: ClientLike,
    url: str,
    referer: str,
    *,
    data: Any = "",
    inner_key: str | None = None,
) -> list[dict[str, Any]] | dict[str, Any]:
    """POST a query endpoint and unwrap ``datas.{inner_key}.rows``.

    Returns the rows list when ``inner_key`` is given, otherwise the
    first row dict (used for ``cxxsjbxx`` which always has one row).
    """
    resp = client.session.post(
        url,
        headers=xhr_headers(referer, form=True),
        data=data,
        timeout=client.timeout,
    )
    resp.raise_for_status()
    payload = resp.json()
    datas = payload.get("datas") or {}
    if inner_key is None:
        # Take the first key under datas (e.g. "cxxsjbxx") and return its first row
        for v in datas.values():
            rows = (v or {}).get("rows") or []
            if rows:
                return rows[0]
        raise RuntimeError(f"{url} returned no rows: {payload}")
    sub = datas.get(inner_key) or {}
    return sub.get("rows") or []


def fetch_student_basic_info(
    client: ClientLike,
    *,
    referer: str | None = None,
    ensure_session: bool = True,
) -> dict[str, Any]:
    """Return the basic-info row (``cxxsjbxx``) as a flat dict."""
    if ensure_session:
        referer = bootstrap_jbxxapp_session(client)
    elif referer is None:
        raise ValueError(
            "referer must be provided when ensure_session is False"
        )
    return _post_rows(client, JBXXAPP_BASIC_INFO_URL, referer)  # type: ignore[return-value]


def fetch_student_family_info(
    client: ClientLike,
    *,
    referer: str | None = None,
    ensure_session: bool = True,
) -> list[dict[str, Any]]:
    """Return the family-member rows (``txxsjtxx``) as a list of dicts."""
    if ensure_session:
        referer = bootstrap_jbxxapp_session(client)
    elif referer is None:
        raise ValueError(
            "referer must be provided when ensure_session is False"
        )
    return _post_rows(client, JBXXAPP_FAMILY_INFO_URL, referer,
                      inner_key="txxsjtxx")  # type: ignore[return-value]


def fetch_education_history(
    client: ClientLike,
    *,
    student_id: str | None = None,
    referer: str | None = None,
    ensure_session: bool = True,
) -> list[dict[str, Any]]:
    """Return the education-history rows (``dxcj/txxxjl``).

    Each row is a school the student attended (e.g. primary, middle,
    high school).  ``student_id`` defaults to ``client.username``.
    """
    if ensure_session:
        referer = bootstrap_jbxxapp_session(client)
    elif referer is None:
        raise ValueError(
            "referer must be provided when ensure_session is False"
        )
    _init_dxcj(client, referer)
    sid = student_id or getattr(client, "username", None) or ""
    return _post_rows(client, JBXXAPP_EDUCATION_HISTORY_URL, referer,
                      data={"XSBH": sid}, inner_key="txxxjl")  # type: ignore[return-value]


def fetch_social_experience(
    client: ClientLike,
    *,
    student_id: str | None = None,
    referer: str | None = None,
    ensure_session: bool = True,
) -> list[dict[str, Any]]:
    """Return the social-experience rows (``dxcj/txshjl``)."""
    if ensure_session:
        referer = bootstrap_jbxxapp_session(client)
    elif referer is None:
        raise ValueError(
            "referer must be provided when ensure_session is False"
        )
    _init_dxcj(client, referer)
    sid = student_id or getattr(client, "username", None) or ""
    return _post_rows(client, JBXXAPP_SOCIAL_HISTORY_URL, referer,
                      data={"XSBH": sid}, inner_key="txshjl")  # type: ignore[return-value]


def fetch_exam_scores(
    client: ClientLike,
    *,
    student_id: str | None = None,
    referer: str | None = None,
    ensure_session: bool = True,
) -> list[dict[str, Any]]:
    """Return the exam-score rows (``dxcj/txkscj``).

    Each row is one subject's score (e.g. one row per 高考 subject).
    Empty for students who have no exam-score data on file.
    """
    if ensure_session:
        referer = bootstrap_jbxxapp_session(client)
    elif referer is None:
        raise ValueError(
            "referer must be provided when ensure_session is False"
        )
    _init_dxcj(client, referer)
    sid = student_id or getattr(client, "username", None) or ""
    return _post_rows(client, JBXXAPP_EXAM_SCORES_URL, referer,
                      data={"XSBH": sid}, inner_key="txkscj")  # type: ignore[return-value]


def fetch_student_photo(
    client: ClientLike,
    photo_id: str,
    *,
    referer: str | None = None,
    ensure_session: bool = True,
) -> bytes:
    """Download the JPG bytes for the student's portrait (``XSZP``)."""
    if ensure_session:
        referer = bootstrap_jbxxapp_session(client)
    elif referer is None:
        raise ValueError(
            "referer must be provided when ensure_session is False"
        )

    meta_url = EMAP_PHOTO_META_URL_TEMPLATE.format(photo_id=photo_id)
    meta = client.session.post(
        meta_url,
        headers=xhr_headers(referer, form=True),
        data="",
        timeout=client.timeout,
    )
    meta.raise_for_status()
    items = meta.json().get("items", [])
    if not items:
        raise RuntimeError(
            f"photo metadata empty for {photo_id}: {meta.text[:200]}"
        )
    file_url = LEGACY_EGATE_HOST + items[0]["fileUrl"]
    resp = client.session.get(
        file_url,
        headers={"Referer": referer},
        timeout=client.timeout,
    )
    resp.raise_for_status()
    return resp.content


def fetch_student_profile(
    client: ClientLike,
    *,
    include_photo: bool = True,
    include_education: bool = True,
    include_social: bool = True,
    include_exam: bool = True,
) -> StudentProfile:
    """One-stop fetch — bootstrap + every section + photo.

    Each ``include_*`` flag can be set to ``False`` to skip that fetch
    (useful when latency matters).  Sections that are skipped come back
    as empty tuples / lists.
    """
    referer = bootstrap_jbxxapp_session(client)
    basic = fetch_student_basic_info(
        client, referer=referer, ensure_session=False
    )
    family = fetch_student_family_info(
        client, referer=referer, ensure_session=False
    )

    education: list[dict[str, Any]] = []
    social: list[dict[str, Any]] = []
    exam: list[dict[str, Any]] = []
    if include_education:
        try:
            education = fetch_education_history(
                client, referer=referer, ensure_session=False
            )
        except Exception:
            education = []
    if include_social:
        try:
            social = fetch_social_experience(
                client, referer=referer, ensure_session=False
            )
        except Exception:
            social = []
    if include_exam:
        try:
            exam = fetch_exam_scores(
                client, referer=referer, ensure_session=False
            )
        except Exception:
            exam = []

    photo_bytes: bytes | None = None
    if include_photo and basic.get("XSZP"):
        try:
            photo_bytes = fetch_student_photo(
                client, basic["XSZP"], referer=referer, ensure_session=False
            )
        except Exception:
            photo_bytes = None

    return StudentProfile.from_payloads(
        basic=basic,
        family=family,
        education=education,
        social=social,
        exam=exam,
        photo_bytes=photo_bytes,
    )
