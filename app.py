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

def is_in_time_ranges(rt, time_ranges_seconds):
    """Check if retention time falls within any of the time ranges."""
    if rt is None:
        return True  # 保留无法确定时间的谱图
    for start, end in time_ranges_seconds:
        if start <= rt <= end:
            return True
    return False

def trim_and_merge_mzml(input_path, output_path, time_ranges_minutes):
    """
    从 mzML 文件中提取多个时间段的数据，合并成一个新文件。
    time_ranges_minutes: list of (start_min, end_min) tuples
    """
    # 转换为秒
    time_ranges_seconds = [(start*60, end*60) for start, end in time_ranges_minutes]
    
    tree = etree.parse(input_path)
    root = tree.getroot()
    
    spectra = root.findall('.//mzml:spectrum', namespaces=NS)
    total_spectra = len(spectra)
    
    # 筛选属于指定时间段的谱图
    kept_spectra = []
    for sp in spectra:
        rt = get_retention_time(sp)
        if is_in_time_ranges(rt, time_ranges_seconds):
            kept_spectra.append(sp)
        else:
            # 从树中删除
            parent = sp.getparent()
            if parent is not None:
                parent.remove(sp)
    
    kept_count = len(kept_spectra)
    
    # 更新 spectrumList 的 count
    spectrum_lists = root.findall('.//mzml:spectrumList', namespaces=NS)
    for sl in spectrum_lists:
        sl.set('count', str(kept_count))
    
    # 更新 run 信息
    run_elem = root.find('.//mzml:run', namespaces=NS)
    if run_elem is not None:
        # 计算总时长（最晚结束时间 - 最早开始时间）
        if kept_spectra:
            all_rts = [get_retention_time(sp) for sp in kept_spectra if get_retention_time(sp) is not None]
            if all_rts:
                total_duration = max(all_rts) - min(all_rts)
                run_elem.set('durationInSeconds', str(total_duration))
        
        # 更新时间戳
        start_ts = run_elem.get('startTimeStamp')
        if start_ts and kept_spectra:
            rts = [get_retention_time(sp) for sp in kept_spectra if get_retention_time(sp) is not None]
            if rts:
                try:
                    dt_start = datetime.fromisoformat(start_ts.rstrip('Z'))
                    dt_end = dt_start + timedelta(seconds=max(rts))
                    end_ts = dt_end.isoformat(timespec='milliseconds') + 'Z'
                    run_elem.set('endTimeStamp', end_ts)
                except Exception as e:
                    st.warning(f"无法更新 endTimeStamp: {e}")
    
    # 添加处理信息到文件描述（可选）
    comment_elem = root.find('.//mzml:cvParam[@accession="MS:1000590"]', namespaces=NS)
    if comment_elem is None:
        # 在文件末尾添加注释信息
        comment = etree.SubElement(root, 'cvParam', 
                                   accession="MS:1000590",
                                   name="comment",
                                   value=f"Merged from time ranges: {time_ranges_minutes}")
    
    # 删除索引块（偏移量已失效）
    for idx_list in root.findall('.//mzml:indexList', namespaces=NS):
        idx_list.getparent().remove(idx_list)
    for offset in root.findall('.//mzml:indexListOffset', namespaces=NS):
        offset.getparent().remove(offset)
    
    tree.write(output_path, encoding='utf-8', xml_declaration=True, pretty_print=False)
    return kept_count, total_spectra

def main():
    st.set_page_config(page_title="mzML 多时间段截取工具", layout="wide")
    st.title("✂️ mzML 多时间段截取与合并工具")
    st.markdown("""
    从一个 mzML 文件中提取多个时间段的数据，合并输出为一个新文件。
    例如：0-2 min、3-5 min、7-9 min 会被合并成一个连续的质谱文件。
    """)
    
    # 文件上传部分
    uploaded_files = st.file_uploader(
        "选择一个或多个 mzML 文件",
        type=["mzML", "mzml"],
        accept_multiple_files=True
    )
    
    # 时间段设置部分
    st.subheader("⏰ 设置时间段")
    
    # 初始化 session state 存储时间段
    if 'time_ranges' not in st.session_state:
        st.session_state.time_ranges = [[0.0, 12.0]]  # 默认一个时间段
    
    # 添加/删除时间段的按钮
    col1, col2 = st.columns([1, 5])
    with col1:
        if st.button("➕ 添加时间段"):
            st.session_state.time_ranges.append([0.0, 5.0])
    with col2:
        if len(st.session_state.time_ranges) > 1:
            if st.button("➖ 删除最后一段"):
                st.session_state.time_ranges.pop()
    
    # 显示所有时间段输入框
    ranges_to_remove = []
    for idx, time_range in enumerate(st.session_state.time_ranges):
        col1, col2, col3, col4 = st.columns([2, 2, 2, 1])
        with col1:
            start = st.number_input(
                f"段 {idx+1} 开始 (min)",
                min_value=0.0,
                max_value=60.0,
                value=float(time_range[0]),
                step=0.5,
                key=f"start_{idx}"
            )
        with col2:
            end = st.number_input(
                f"段 {idx+1} 结束 (min)",
                min_value=0.0,
                max_value=60.0,
                value=float(time_range[1]),
                step=0.5,
                key=f"end_{idx}"
            )
        with col3:
            if start >= end:
                st.error("❌ 开始时间必须小于结束时间")
        with col4:
            if len(st.session_state.time_ranges) > 1:
                if st.button("🗑️", key=f"del_{idx}"):
                    ranges_to_remove.append(idx)
        
        # 更新 session state
        st.session_state.time_ranges[idx] = [start, end]
    
    # 删除标记的时间段
    for idx in sorted(ranges_to_remove, reverse=True):
        st.session_state.time_ranges.pop(idx)
    
    # 显示当前选择的时间段概览
    if st.session_state.time_ranges:
        st.info(f"📊 将提取 {len(st.session_state.time_ranges)} 个时间段: " + 
                ", ".join([f"{r[0]:.1f}-{r[1]:.1f} min" for r in st.session_state.time_ranges]))
    
    # 处理按钮
    if uploaded_files and st.button("🚀 开始处理", type="primary"):
        if len(uploaded_files) == 0:
            st.warning("请至少上传一个文件")
            return
        
        # 验证时间段
        valid_ranges = []
        for start, end in st.session_state.time_ranges:
            if start < end:
                valid_ranges.append((start, end))
            else:
                st.error(f"时间段 {start}-{end} 无效，跳过")
        
        if not valid_ranges:
            st.error("请至少设置一个有效的时间段")
            return
        
        # 创建临时目录
        with tempfile.TemporaryDirectory() as tmpdir:
            zip_path = os.path.join(tmpdir, "trimmed_mzml_files.zip")
            results = []
            
            progress_bar = st.progress(0)
            status_text = st.empty()
            
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                for idx, uploaded_file in enumerate(uploaded_files):
                    original_name = uploaded_file.name
                    status_text.text(f"正在处理: {original_name} ({idx+1}/{len(uploaded_files)})")
                    
                    # 保存上传文件
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".mzML") as tmp_in:
                        tmp_in.write(uploaded_file.getvalue())
                        tmp_in_path = tmp_in.name
                    
                    try:
                        # 输出临时文件路径
                        with tempfile.NamedTemporaryFile(delete=False, suffix=".mzML") as tmp_out:
                            tmp_out_path = tmp_out.name
                        
                        kept, total = trim_and_merge_mzml(tmp_in_path, tmp_out_path, valid_ranges)
                        
                        # 生成输出文件名
                        base, ext = os.path.splitext(original_name)
                        ranges_str = "_".join([f"{start:.1f}_{end:.1f}" for start, end in valid_ranges])
                        output_filename = f"{base}_merged_{ranges_str}min{ext}"
                        zf.write(tmp_out_path, arcname=output_filename)
                        
                        results.append((original_name, f"✅ 保留 {kept}/{total} 个谱图", valid_ranges))
                    except Exception as e:
                        results.append((original_name, f"❌ 错误: {str(e)[:100]}", valid_ranges))
                    finally:
                        # 清理临时文件
                        if os.path.exists(tmp_in_path):
                            os.remove(tmp_in_path)
                        if 'tmp_out_path' in locals() and os.path.exists(tmp_out_path):
                            os.remove(tmp_out_path)
                    
                    progress_bar.progress((idx + 1) / len(uploaded_files))
            
            status_text.text("处理完成！准备下载...")
            
            # 显示结果
            st.subheader("📋 处理结果")
            for name, status, ranges in results:
                with st.expander(f"{name}"):
                    st.write(f"状态: {status}")
                    st.write(f"提取时间段: {', '.join([f'{r[0]:.1f}-{r[1]:.1f} min' for r in ranges])}")
            
            # 提供下载
            with open(zip_path, "rb") as f:
                zip_data = f.read()
            
            ranges_summary = "_".join([f"{r[0]}_{r[1]}" for r in valid_ranges[:3]])
            if len(valid_ranges) > 3:
                ranges_summary += f"_etc{len(valid_ranges)}"
            
            st.download_button(
                label="📦 下载所有合并后的文件 (ZIP)",
                data=zip_data,
                file_name=f"mzml_merged_{ranges_summary}min.zip",
                mime="application/zip"
            )

if __name__ == "__main__":
    main()
