import streamlit as st
import tempfile
import os
import re
import zipfile
from lxml import etree
from datetime import datetime, timedelta

# mzML 命名空间
NS = {'mzml': 'http://psi.hupo.org/ms/mzml'}

def get_retention_time(spectrum_elem):
    """Extract retention time in seconds from a spectrum element."""
    cvparam = spectrum_elem.find('.//mzml:cvParam[@accession="MS:1000016"]', namespaces=NS)
    if cvparam is not None and 'value' in cvparam.attrib:
        return float(cvparam.attrib['value'])
    return None

def trim_mzml(input_path, output_path, max_minutes=12):
    """Trim mzML file to first max_minutes minutes. Returns (kept_count, total_count)."""
    max_seconds = max_minutes * 60.0

    tree = etree.parse(input_path)
    root = tree.getroot()

    spectra = root.findall('.//mzml:spectrum', namespaces=NS)
    total_spectra = len(spectra)

    kept_count = 0
    for sp in spectra:
        rt = get_retention_time(sp)
        if rt is None:
            kept_count += 1
        elif rt <= max_seconds:
            kept_count += 1
        else:
            parent = sp.getparent()
            if parent is not None:
                parent.remove(sp)

    # 更新 spectrumList 的 count
    spectrum_lists = root.findall('.//mzml:spectrumList', namespaces=NS)
    for sl in spectrum_lists:
        sl.set('count', str(kept_count))

    # 更新 run 中的 duration 和 endTimeStamp
    run_elem = root.find('.//mzml:run', namespaces=NS)
    if run_elem is not None:
        run_elem.set('durationInSeconds', str(max_seconds))
        start_ts = run_elem.get('startTimeStamp')
        if start_ts:
            try:
                dt_start = datetime.fromisoformat(start_ts.rstrip('Z'))
                dt_end = dt_start + timedelta(seconds=max_seconds)
                end_ts = dt_end.isoformat(timespec='milliseconds') + 'Z'
                run_elem.set('endTimeStamp', end_ts)
            except Exception as e:
                st.warning(f"无法更新 endTimeStamp: {e}")

    # 删除索引块（偏移量已失效）
    for idx_list in root.findall('.//mzml:indexList', namespaces=NS):
        idx_list.getparent().remove(idx_list)
    for offset in root.findall('.//mzml:indexListOffset', namespaces=NS):
        offset.getparent().remove(offset)

    tree.write(output_path, encoding='utf-8', xml_declaration=True, pretty_print=False)
    return kept_count, total_spectra

def main():
    st.set_page_config(page_title="mzML 批量截取工具", layout="centered")
    st.title("📂 mzML 批量截取工具")
    st.markdown("上传多个 mzML 文件，统一截取前 **N 分钟** 的质谱数据，打包下载为 ZIP。")

    uploaded_files = st.file_uploader(
        "选择一个或多个 mzML 文件",
        type=["mzML", "mzml"],
        accept_multiple_files=True
    )
    minutes = st.number_input("截取前多少分钟？", min_value=0.1, max_value=60.0, value=12.0, step=0.5)

    if uploaded_files and st.button("开始批量截取"):
        if len(uploaded_files) == 0:
            st.warning("请至少上传一个文件")
            return

        # 创建临时目录存放处理后的文件
        with tempfile.TemporaryDirectory() as tmpdir:
            zip_path = os.path.join(tmpdir, "trimmed_mzml_files.zip")
            results = []  # 存储 (原始文件名, 状态信息)

            progress_bar = st.progress(0)
            status_text = st.empty()

            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                for idx, uploaded_file in enumerate(uploaded_files):
                    original_name = uploaded_file.name
                    status_text.text(f"正在处理: {original_name} ({idx+1}/{len(uploaded_files)})")

                    # 保存上传文件到临时文件
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".mzML") as tmp_in:
                        tmp_in.write(uploaded_file.getvalue())
                        tmp_in_path = tmp_in.name

                    try:
                        # 输出临时文件路径
                        with tempfile.NamedTemporaryFile(delete=False, suffix=".mzML") as tmp_out:
                            tmp_out_path = tmp_out.name

                        kept, total = trim_mzml(tmp_in_path, tmp_out_path, max_minutes=minutes)

                        # 将结果文件添加到 ZIP，保持原名或添加后缀
                        base, ext = os.path.splitext(original_name)
                        output_filename = f"{base}_trimmed_{int(minutes)}min{ext}"
                        zf.write(tmp_out_path, arcname=output_filename)

                        results.append((original_name, f"✅ 谱图 {kept}/{total}"))
                    except Exception as e:
                        results.append((original_name, f"❌ 错误: {str(e)[:100]}"))
                    finally:
                        # 清理临时输入文件
                        if os.path.exists(tmp_in_path):
                            os.remove(tmp_in_path)
                        if 'tmp_out_path' in locals() and os.path.exists(tmp_out_path):
                            os.remove(tmp_out_path)

                    # 更新进度
                    progress_bar.progress((idx + 1) / len(uploaded_files))

            status_text.text("处理完成！准备下载...")

            # 显示每个文件的结果
            st.subheader("处理结果")
            for name, status in results:
                st.write(f"- {name}: {status}")

            # 提供 ZIP 下载
            with open(zip_path, "rb") as f:
                zip_data = f.read()
            st.download_button(
                label="📦 下载所有截取后的文件 (ZIP)",
                data=zip_data,
                file_name=f"trimmed_mzml_{int(minutes)}min.zip",
                mime="application/zip"
            )

if __name__ == "__main__":
    main()
