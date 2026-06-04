import streamlit as st
import tempfile
import os
import re
from lxml import etree
from datetime import datetime, timedelta

# mzML 命名空间
NS = {'mzml': 'http://psi.hupo.org/ms/mzml'}

def parse_iso8601_duration(dur_str):
    """Convert ISO8601 duration like PT12M34.5S to total seconds."""
    match = re.match(r'PT(\d+(?:\.\d+)?)S', dur_str)
    if match:
        return float(match.group(1))
    raise ValueError(f"Unsupported duration format: {dur_str}")

def get_retention_time(spectrum_elem):
    """Extract retention time in seconds from a spectrum element."""
    cvparam = spectrum_elem.find('.//mzml:cvParam[@accession="MS:1000016"]', namespaces=NS)
    if cvparam is not None and 'value' in cvparam.attrib:
        return float(cvparam.attrib['value'])
    return None

def trim_mzml(input_path, output_path, max_minutes=12):
    """Trim mzML file to first max_minutes minutes."""
    max_seconds = max_minutes * 60.0

    # 解析整个文件
    tree = etree.parse(input_path)
    root = tree.getroot()

    spectra = root.findall('.//mzml:spectrum', namespaces=NS)
    total_spectra = len(spectra)

    # 筛选谱图（删除超时的）
    kept_count = 0
    for sp in spectra:
        rt = get_retention_time(sp)
        if rt is None:
            # 保留无法确定时间的谱图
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

    # 写出文件
    tree.write(output_path, encoding='utf-8', xml_declaration=True, pretty_print=False)
    return kept_count, total_spectra

def main():
    st.set_page_config(page_title="mzML 时间截取工具", layout="centered")
    st.title("⏱️ mzML 文件截取工具")
    st.markdown("上传 mzML 文件，截取前 **N 分钟** 的质谱数据，输出新的 mzML 文件。")

    uploaded_file = st.file_uploader("选择 mzML 文件", type=["mzML", "mzml"])
    minutes = st.number_input("截取前多少分钟？", min_value=0.1, max_value=60.0, value=12.0, step=0.5)

    if uploaded_file is not None and st.button("开始截取"):
        # 保存上传文件到临时文件
        with tempfile.NamedTemporaryFile(delete=False, suffix=".mzML") as tmp_in:
            tmp_in.write(uploaded_file.getvalue())
            tmp_in_path = tmp_in.name

        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".mzML") as tmp_out:
                tmp_out_path = tmp_out.name

            with st.spinner(f"正在处理，保留前 {minutes} 分钟数据..."):
                kept, total = trim_mzml(tmp_in_path, tmp_out_path, max_minutes=minutes)

            st.success(f"✅ 处理完成！原始谱图数: {total}，保留谱图数: {kept}")

            # 提供下载按钮
            with open(tmp_out_path, "rb") as f:
                output_data = f.read()
            st.download_button(
                label="📥 下载截取后的 mzML 文件",
                data=output_data,
                file_name=f"trimmed_{uploaded_file.name}",
                mime="application/xml"
            )
        except Exception as e:
            st.error(f"处理失败: {str(e)}")
        finally:
            # 清理临时文件
            if os.path.exists(tmp_in_path):
                os.remove(tmp_in_path)
            if 'tmp_out_path' in locals() and os.path.exists(tmp_out_path):
                os.remove(tmp_out_path)

if __name__ == "__main__":
    main()
