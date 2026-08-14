"""Streamlit app: batch QR codes with auto-fetched or uploaded center logos."""

from __future__ import annotations

import io

import streamlit as st

from qr_generator import (
    ERROR_LEVELS,
    fetch_site_image,
    images_to_zip,
    load_logo,
    make_qr_with_logo,
    parse_urls,
    safe_filename,
)

st.set_page_config(
    page_title="QR 일괄 생성기",
    page_icon="▣",
    layout="wide",
)

st.title("QR 코드 일괄 생성")
st.caption(
    "여러 URL을 한 번에 QR로 만들고, 각 URL 페이지의 이미지(og:image/파비콘)를 "
    "가운데에 자동으로 넣습니다."
)

with st.sidebar:
    st.header("옵션")
    box_size = st.slider("해상도 (box size)", min_value=4, max_value=20, value=10)
    border = st.slider("여백 (border)", min_value=1, max_value=6, value=2)
    logo_ratio = st.slider(
        "로고 크기 비율",
        min_value=0.10,
        max_value=0.25,
        value=0.18,
        step=0.01,
        help="QR 한 변 대비 로고 크기. 너무 크면 스캔이 어려울 수 있습니다.",
    )
    ec_label = st.selectbox(
        "에러 정정 레벨",
        options=list(ERROR_LEVELS.keys()),
        index=3,
        help="로고를 넣을 때는 H(~30%)를 권장합니다.",
    )
    fill_color = st.color_picker("QR 색상", "#000000")
    back_color = st.color_picker("배경 색상", "#FFFFFF")
    preview_limit = st.number_input("미리보기 개수", min_value=1, max_value=24, value=6)
    fetch_timeout = st.slider("이미지 가져오기 제한(초)", min_value=3, max_value=20, value=10)

col_input, col_logo = st.columns([2, 1])

with col_input:
    st.subheader("URL 입력")
    url_text = st.text_area(
        "한 줄에 URL 하나 (또는 url,라벨)",
        height=220,
        placeholder="https://example.com\nhttps://example.org/path\nhttps://shop.example.com,매장",
    )
    csv_file = st.file_uploader("또는 CSV/텍스트 파일 업로드", type=["csv", "txt"])

with col_logo:
    st.subheader("가운데 이미지")
    logo_mode = st.radio(
        "이미지 소스",
        options=["URL에서 자동 가져오기", "공통 로고 업로드", "이미지 없음"],
        index=0,
    )
    logo_file = None
    if logo_mode == "공통 로고 업로드":
        logo_file = st.file_uploader("이미지 (PNG/JPG)", type=["png", "jpg", "jpeg", "webp"])
        if logo_file is not None:
            st.image(logo_file, caption="업로드된 로고", width=160)
    elif logo_mode == "URL에서 자동 가져오기":
        st.caption("우선순위: og:image → 사이트 아이콘 → favicon")

urls: list[str] = []
if csv_file is not None:
    raw = csv_file.getvalue().decode("utf-8-sig", errors="replace")
    urls.extend(parse_urls(raw))
if url_text.strip():
    urls.extend(parse_urls(url_text))

seen: set[str] = set()
unique_urls: list[str] = []
for u in urls:
    if u not in seen:
        seen.add(u)
        unique_urls.append(u)

st.info(f"인식된 URL: **{len(unique_urls)}**개")

generate = st.button("QR 생성", type="primary", disabled=len(unique_urls) == 0)

if generate:
    shared_logo = None
    if logo_mode == "공통 로고 업로드" and logo_file is not None:
        shared_logo = load_logo(logo_file)

    progress = st.progress(0.0, text="생성 중…")
    results: list[tuple[str, object]] = []
    logo_status: list[str] = []
    total = len(unique_urls)

    for i, url in enumerate(unique_urls, start=1):
        logo = shared_logo
        status = "공통 로고" if shared_logo is not None else "없음"

        if logo_mode == "URL에서 자동 가져오기":
            progress.progress((i - 1) / total, text=f"{i}/{total} 이미지 가져오는 중… {url}")
            fetched = fetch_site_image(url, timeout=float(fetch_timeout))
            if fetched is not None:
                logo = fetched
                status = "자동"
            else:
                logo = None
                status = "실패(로고 없음)"

        img = make_qr_with_logo(
            url,
            logo,
            box_size=box_size,
            border=border,
            fill_color=fill_color,
            back_color=back_color,
            logo_ratio=logo_ratio,
            error_correction=ERROR_LEVELS[ec_label],
        )
        name = safe_filename(url, i)
        results.append((name, img))
        logo_status.append(status)
        progress.progress(i / total, text=f"{i}/{total} QR 생성 중…")

    progress.empty()
    auto_ok = sum(1 for s in logo_status if s == "자동")
    auto_fail = sum(1 for s in logo_status if s.startswith("실패"))
    msg = f"{len(results)}개 QR 코드를 생성했습니다."
    if logo_mode == "URL에서 자동 가져오기":
        msg += f" (이미지 성공 {auto_ok} / 실패 {auto_fail})"
    st.success(msg)

    zip_bytes = images_to_zip(results)
    st.download_button(
        "ZIP으로 모두 다운로드",
        data=zip_bytes,
        file_name="qrcodes.zip",
        mime="application/zip",
    )

    st.subheader("미리보기")
    show = results[: int(preview_limit)]
    cols = st.columns(min(3, len(show)) or 1)
    for idx, (name, img) in enumerate(show):
        with cols[idx % len(cols)]:
            st.image(
                img,
                caption=f"{name}\n{unique_urls[idx]}\n로고: {logo_status[idx]}",
                use_container_width=True,
            )
            png_buf = io.BytesIO()
            img.convert("RGB").save(png_buf, format="PNG")
            st.download_button(
                "PNG",
                data=png_buf.getvalue(),
                file_name=name,
                mime="image/png",
                key=f"dl_{idx}",
            )
