import os
import shutil
import qrcode
import cv2
import argparse
os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import subprocess
import signal
import sys
import time
import psutil
import json
import shlex

from concurrent.futures import ThreadPoolExecutor
from math import log10, sqrt

ffmpeg_path = shutil.which("ffmpeg") or "ffmpeg"
fps = 30
qr_detector = None
qr_detector_kind = None
DEFAULT_FORCE_FIELDTRIALS = (
    "WebRTC-Bwe-StableBandwidthEstimate/Enabled/"
    "WebRTC-Bwe-ProbeRateFallback/Enabled/"
    "WebRTC-AddPacingToCongestionWindowPushback/Enabled/"
)


def get_qr_detector():
    global qr_detector, qr_detector_kind
    if qr_detector is not None:
        return qr_detector, qr_detector_kind

    base_dir = os.path.dirname(os.path.abspath(__file__))
    detect_proto = os.path.join(base_dir, "detect.prototxt")
    detect_model = os.path.join(base_dir, "detect.caffemodel")
    sr_proto = os.path.join(base_dir, "sr.prototxt")
    sr_model = os.path.join(base_dir, "sr.caffemodel")
    model_files = [detect_proto, detect_model, sr_proto, sr_model]

    if hasattr(cv2, "wechat_qrcode_WeChatQRCode") and all(
        os.path.exists(path) for path in model_files
    ):
        qr_detector = cv2.wechat_qrcode_WeChatQRCode(
            detect_proto, detect_model, sr_proto, sr_model
        )
        qr_detector_kind = "wechat"
    else:
        qr_detector = cv2.QRCodeDetector()
        qr_detector_kind = "opencv"

    return qr_detector, qr_detector_kind


def decode_qr_with_opencv(detector, image):
    height, width = image.shape[:2]
    crop_size = max(138, int(round(width * 160 / 1920)))
    anchors = [
        (30 / 1920, 30 / 1080),
        (960 / 1920, 30 / 1080),
        (1700 / 1920, 30 / 1080),
    ]
    candidates = []

    for rel_x, rel_y in anchors:
        start_x = min(max(int(round(width * rel_x)), 0), max(width - 1, 0))
        start_y = min(max(int(round(height * rel_y)), 0), max(height - 1, 0))
        end_x = min(start_x + crop_size, width)
        end_y = min(start_y + crop_size, height)
        crop = image[start_y:end_y, start_x:end_x]
        if crop.size == 0:
            continue
        candidates.append(crop)
        candidates.append(cv2.resize(crop, None, fx=2.0, fy=2.0,
                                     interpolation=cv2.INTER_CUBIC))

    candidates.append(image)

    for candidate in candidates:
        res, _, _ = detector.detectAndDecode(candidate)
        if res:
            return res
        if hasattr(detector, "detectAndDecodeMulti"):
            try:
                ok, decoded_info, _, _ = detector.detectAndDecodeMulti(candidate)
                if ok:
                    for item in decoded_info:
                        if item:
                            return item
            except Exception:
                pass

    return None

## Generate qrcode and overlay to video
def gen_qrcode_pic(num, data_dir):
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=6,
        border=1,
    )
    qr.add_data(str(num))
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    img.save(data_dir + "/qrcode_"+str(num)+".png")

def gen_qrcode(cfg, num):
    data_dir = "../qrcode/"+cfg.data
    os.system("rm -rf " + data_dir)
    os.system("mkdir -p " + data_dir)

    for i in range(1, num+1):
        gen_qrcode_pic(i, data_dir)
    ffmpeg_command = ffmpeg_path + " -f image2 -r "+ str(fps) +" -i " + data_dir + "/qrcode_%d.png -pix_fmt yuv420p " + data_dir + "/qrcode_output.yuv -y"

    os.system(ffmpeg_command)

def overlay_qrcode_to_video(cfg):
    video_path = "../data/" + cfg.data + ".yuv"

    if not os.path.exists(video_path):
        mp4_video_path = "../data/" + cfg.data + ".mp4"
        if not os.path.exists(mp4_video_path):
            sys.exit(f"Error: {video_path} not exsist!")
        else:
            os.system(f"ffmpeg -i {mp4_video_path} {video_path} -y")

    if not os.path.exists(video_path):
        sys.exit(f"Error: {video_path} not exsist!")

    file_stats = os.stat(video_path)
    i420_frame_size = 3 * cfg.width * cfg.height / 2
    frame_count = int(file_stats.st_size / i420_frame_size)

    print(f'Frame count: {frame_count}')

    send_pic = "../send/" + cfg.data

    if os.path.exists(send_pic):
        return

    gen_qrcode(cfg, frame_count)
    os.system("mkdir -p "+send_pic)

    qrcode_path = "../qrcode/" + cfg.data + "/qrcode_output.yuv"
    output_path = "../data/" + cfg.data + "_qrcode.yuv"
    ffmpeg_command = ffmpeg_path + " -s " + str(cfg.width) + "x" + str(cfg.height) + " -i " +\
                        video_path + " -s 138x138 -i " +\
                        qrcode_path + " -s 138x138 -i " +\
                        qrcode_path + " -s 138x138 -i " +\
                        qrcode_path + " -filter_complex \"[0][1]overlay=30:30[v1]; " +\
                                        "[v1][2]overlay=960:30[v2]; " +\
                                        "[v2][3]overlay=1700:30[v3]\" -map \"[v3]\" " +\
                        output_path + " -y"
    print(ffmpeg_command)
    os.system(ffmpeg_command)

    ffmpeg_command = ffmpeg_path + " -s " + str(cfg.width) + "x" + str(cfg.height) + " -i " +\
                        output_path + " ../send/"+ cfg.data + "/frame%d.png -y"
    os.system(ffmpeg_command)

## Decode received video
def scan_qrcode_each(png_path, pre_send_index):
    if os.path.exists(png_path):
        image = cv2.imread(png_path)
        detector, detector_kind = get_qr_detector()
        if detector_kind == "wechat":
            res, _ = detector.detectAndDecode(image)
            if len(res) > 0:
                return res[0]
        else:
            res = decode_qr_with_opencv(detector, image)
            if res:
                return res
        return pre_send_index
    else:
        sys.exit(f"Error: {png_path} not exsist!")

def scan_qrcode_fast(recv_raw_frames_dir, received_frame_cnt):
    drop_frames_index = []
    receive_correspoding_send_index = []
    pre_send_index = 0

    for i in range(1, received_frame_cnt + 1):
        png_path = recv_raw_frames_dir + "frame" + str(i) + ".png"
        send_index = int(scan_qrcode_each(png_path, pre_send_index))
        if pre_send_index + 1 < send_index:
            drop_frames_index.extend(range(pre_send_index + 1, send_index))
        receive_correspoding_send_index.append(send_index)
        pre_send_index = send_index

    return drop_frames_index, receive_correspoding_send_index

def write_data_to_file(data_lists, file):
    with open(file, 'w') as f_file:
        data_len = min([len(x) for x in data_lists])
        for i in range(data_len):
            content = ""
            for data in data_lists:
                content = content + str(data[i]) + ","
            content += "\n"
            f_file.write(content)

def read_data_from_file(file, count, data_lists, seperator, strict_mode = True):
    lines = open(file,'r').read().split('\n')
    for line in lines:
        line = line.split(seperator)
        if strict_mode:
            if len(line) != count:
                continue
            for i in range(count):
                if line[i].isdigit():
                    data_lists[i].append(int(line[i]))
        else:
            if len(line) < count:
                continue
            for i in range(count):
                data_lists[i].append(line[i])

def match_rate_with_frame_index(rate_file, frame_index_file, output_file):
    rate_time = []
    rate = []
    with open(rate_file, "r") as f:
        for lines in f.readlines():
            line = lines.split(",")
            rate_time.append(line[0])
            rate.append(line[1])

    rate_current_index = 0

    f_output = open(output_file, "w")

    with open(frame_index_file, "r") as f:
        for lines in f.readlines():
            line = lines.split(",")
            frame_index = line[0]
            time = int(line[2])

            if rate_current_index >= len(rate_time):
                f_output.write(str(frame_index) + ',' + str(rate[len(rate) - 1]) + '\n')

            for i in range(rate_current_index, len(rate_time) - 1):
                if time < int(rate_time[i + 1]):
                    rate_current_index = i
                    # print(i, frame_index, time, rate[i], rate_time[i + 1])
                    f_output.write(str(frame_index) + ',' + str(time) + ',' + str(rate[i]) + '\n')
                    break

    f_output.close()

def extract_rate_and_framesize(recv_dir):
    send_log_file = recv_dir + "send.log"
    rate_stamp_file = recv_dir + "rate_timestamp.log"
    frame_size_stamp_file = recv_dir + "frame_size_original_timestamp.log"

    os.system("rm -rf " + rate_stamp_file)
    os.system("rm -rf " + frame_size_stamp_file)

    extract_rate_command = "grep \"Send Statistics SetRates\" " + send_log_file + " | awk \'{print $13, $8}\' > " + rate_stamp_file
    extract_frame_size_command = "grep \"Send Statistics Send Frame Size\" " + send_log_file + " | awk \'{print $10, $7}\' > " + frame_size_stamp_file

    os.system(extract_rate_command)
    os.system(extract_frame_size_command)

    rate_time = []
    rate = []
    read_data_from_file(rate_stamp_file, 2, [rate_time, rate], ' ')

    frame_size_time = []
    frame_size = []
    read_data_from_file(frame_size_stamp_file, 2, [frame_size_time, frame_size], ' ')

    return rate_time, rate, frame_size_time, frame_size

def CalculateOverallDelay(rec_dir, res_dir):
    frame_size_file = os.path.join(rec_dir, 'frame_size_original_timestamp.log')
    end_stamp_file = os.path.join(rec_dir, 'end_stamp.log')
    start_stamp_file = os.path.join(rec_dir, 'start_stamp.log')
    overall_delay_file = os.path.join(res_dir, 'overall_delay.log')
    frame_encoded_time = []
    frame_end_index = []
    frame_end_time = []
    frame_start_index = []
    overall_delay = []

    read_data_from_file(frame_size_file, 2, [frame_encoded_time, []], ' ')
    read_data_from_file(end_stamp_file, 3, [[], frame_end_index, frame_end_time], ':')
    read_data_from_file(start_stamp_file, 3, [[], frame_start_index, []], ':')

    frame_encoded_time = [int(x) for x in frame_encoded_time]
    frame_end_index = [int(x) for x in frame_end_index]
    frame_end_time = [int(x) for x in frame_end_time]
    frame_start_index = [int(x) for x in frame_start_index]

    idx = 0
    for i in range(len(frame_end_index)):
        if i > 0 and frame_end_index[i] <= frame_end_index[i - 1]:
            continue
        for j in range(idx, len(frame_start_index)):
            if frame_end_index[i] == frame_start_index[j]:
                idx = j
                time_delay = int(frame_end_time[i]) - int(frame_encoded_time[j])
                overall_delay.append(time_delay)
                break

    write_data_to_file([range(len(overall_delay)), overall_delay], overall_delay_file)
    return overall_delay

def calc_delay_framesize_rate(recv_dir, res_dir):
    time_stamp_start = []
    time_stamp_end = []
    start_frame_idx = []
    end_frame_idx = []
    frame_delay = []
    frame_size = []

    recv_file = recv_dir + "recv.log"
    send_file = recv_dir + "send.log"
    start_time_stamp_file = recv_dir + "start_stamp.log"
    end_time_stamp_file = recv_dir + "end_stamp.log"
    frame_size_file = res_dir + "frame_size.log"
    delay_file = res_dir + "delay.log"
    rate_file = res_dir + "rate.log"
    rate_with_frame_index_file = res_dir + "rate_with_frame_index.log"

    os.system("rm -f " + start_time_stamp_file)
    os.system("rm -f " + end_time_stamp_file)
    os.system("rm -f " + frame_size_file)
    os.system("rm -f " + delay_file)
    os.system("rm -f " + rate_file)
    os.system("rm -f " + rate_with_frame_index_file)

    end_stamp_command = "grep \"Time Stamp\" " + recv_file + " | awk \'{print $4}\' > " + end_time_stamp_file
    start_stamp_command = "grep \"Time Stamp\" " + send_file + " | awk \'{print $4}\' > " + start_time_stamp_file
    os.system(start_stamp_command)
    os.system(end_stamp_command)

    read_data_from_file(start_time_stamp_file, 3, [[], start_frame_idx, time_stamp_start], ":")
    read_data_from_file(end_time_stamp_file, 3, [[], end_frame_idx, time_stamp_end], ":")

    idx = 0
    for i in range(len(time_stamp_end)):
        for j in range(idx, len(time_stamp_start)):
            if end_frame_idx[i] == start_frame_idx[j]:
                idx = j
                time_delay = time_stamp_end[i] - time_stamp_start[j]
                frame_delay.append(time_delay)
                break

    rate_time, rate, frame_size_time, frame_size = extract_rate_and_framesize(recv_dir)
    # frame size byte to kbps
    frame_size_bitrate = [(x * 8 * fps / 1000) for x in frame_size]
    start_time = min(rate_time[0], frame_size_time[0], time_stamp_end[0])
    rate_time = [x - start_time for x in rate_time]
    frame_size_time = [x - start_time for x in frame_size_time]
    time_stamp_end = [x - start_time for x in time_stamp_end]

    write_data_to_file([range(1, len(end_frame_idx) + 1), end_frame_idx, frame_size_time, frame_size, frame_size_bitrate], frame_size_file)
    write_data_to_file([rate_time, rate], rate_file)
    write_data_to_file([range(1, len(end_frame_idx) + 1), end_frame_idx, time_stamp_end, frame_delay], delay_file)
    match_rate_with_frame_index(rate_file, frame_size_file, rate_with_frame_index_file)

    overall_delay = CalculateOverallDelay(recv_dir, res_dir)

    return frame_delay, overall_delay

def calculate_send2receive_index(res_dir, send_frames_dir, receive_correspoding_send_index):
    send2receive_index_file = res_dir + '/send2receive_index.log'

    if os.path.exists(send2receive_index_file):
        os.remove(send2receive_index_file)

    send2receive_index_list = []

    f_send2receive_index_file = open(send2receive_index_file, 'w')
    if len(receive_correspoding_send_index) == 0:
        f_send2receive_index_file.close()
        return send2receive_index_list

    send_start_index = receive_correspoding_send_index[0]
    send_frame_cnt = int(len(os.listdir(send_frames_dir)))
    receive_frame_cnt = len(receive_correspoding_send_index)
    print(send_start_index, receive_frame_cnt)

    receive2send_list_index = 0
    send_index = send_start_index
    last_receive_correspoding_send_index = -1
    while receive2send_list_index < receive_frame_cnt:
        current_receive_index = receive2send_list_index
        current_receive_correspoding_send_index = receive_correspoding_send_index[receive2send_list_index]
        # print(send_index, current_receive_correspoding_send_index, receive2send_list_index)
        while send_index < current_receive_correspoding_send_index:
            f_send2receive_index_file.write(str(send_index) + ',' + str(current_receive_index)+ '\n')
            # print(f'write {send_index},{current_receive_index}')
            send_index += 1
        if current_receive_correspoding_send_index < last_receive_correspoding_send_index:
            print(f"Reach the end of send file, {current_receive_correspoding_send_index} < {last_receive_correspoding_send_index}, {send_index}, {send_frame_cnt}")
            while send_index <= send_frame_cnt:
                f_send2receive_index_file.write(str(send_index) + ',' + str(current_receive_index)+ '\n')
                # print(f'write {send_index},{current_receive_index}')
                send_index += 1
            send_index = 1
            while send_index < current_receive_correspoding_send_index:
                f_send2receive_index_file.write(str(send_index) + ',' + str(current_receive_index)+ '\n')
                # print(f'write {send_index},{current_receive_index}')
                send_index += 1
        receive2send_list_index += 1
        last_receive_correspoding_send_index = current_receive_correspoding_send_index

    f_send2receive_index_file.close()

    return send2receive_index_list

def sync_frames(original_raw_frames_dir, rec_dir, res_dir, width, height):
    receive_raw_frames_dir = f'{rec_dir}raw_frames/'

    updated_send_file_prefix = f'{rec_dir}updated_send'
    updated_rec_file_prefix = f'{rec_dir}updated_recon'

    send2receive_index = []
    send_start_index = -1
    send2receive_index_path = f'{res_dir}send2receive_index.log'
    if not os.path.exists(send2receive_index_path):
        return False

    with open(send2receive_index_path, 'r') as f:
        for line in f.readlines():
            if send_start_index == -1:
                send_start_index = int(line.split(',')[0])
            send2receive_index.append([int(line.split(',')[0]), int(line.split(',')[1])])
    print(f"send_start_index: {send_start_index}")
    print(len(send2receive_index))
    if send_start_index == -1 or len(send2receive_index) == 0:
        return False

    # `send_start_index` is an absolute frame number, not a list offset.
    warmup_frame_count = 10
    start_list_index = min(warmup_frame_count, len(send2receive_index))
    if len(send2receive_index) <= start_list_index:
        return False

    f_output_yuv = open(f'{updated_send_file_prefix}.yuv', 'wb')
    for i in range(start_list_index, len(send2receive_index)):
        send_img_path = original_raw_frames_dir + "frame" + str(send2receive_index[i][0]) + ".png"
        send_img = open(send_img_path, 'rb').read()
        # print(send_img_path)
        f_output_yuv.write(send_img)
    f_output_yuv.close()

    f_output_yuv = open(f'{updated_rec_file_prefix}.yuv', 'wb')
    for i in range(start_list_index, len(send2receive_index)):
        rev_img_path = receive_raw_frames_dir + "frame" + str(send2receive_index[i][1]) + ".png"
        rev_img = open(rev_img_path, 'rb').read()
        # print(rev_img_path)
        f_output_yuv.write(rev_img)
    f_output_yuv.close()

    os.system(f'ffmpeg -s {width}x{height} -i {updated_rec_file_prefix}.yuv -c:v libx264 -preset superfast -qp 0 -y {updated_rec_file_prefix}.mp4')
    os.system(f'ffmpeg -s {width}x{height} -i {updated_send_file_prefix}.yuv -c:v libx264 -preset superfast -qp 0 -y {updated_send_file_prefix}.mp4')
    return True

def calculate_vmaf_score(rec_dir, send_filename, rec_filename):
    vmaf_score_json_file = os.path.join(rec_dir, "updated_recon_vmaf.json")
    vmaf_log_file = os.path.join(rec_dir, "vmaf_ffmpeg.log")
    vmaf_command = (
        f"{ffmpeg_path} -i {rec_dir}/{rec_filename}.mp4 -i {rec_dir}/{send_filename}.mp4 "
        f'-lavfi libvmaf=log_fmt=json:log_path={vmaf_score_json_file} -f null - '
        f"> {vmaf_log_file} 2>&1"
    )
    os.system(vmaf_command)

def generate_head_result(data, ratio):
    data.sort()
    data_len = len(data)
    head_data = data[:int(data_len * ratio)]
    mean_head_data = np.mean(head_data)
    return mean_head_data

def read_json_file(rec_dir, vmaf_score_file):
    vmaf_score_json_file = f'{rec_dir}updated_recon_vmaf.json'
    f_vmaf_score = open(vmaf_score_file, 'w')
    vmaf_scores = []

    with open(vmaf_score_json_file, 'r') as f:
        datas = json.load(f)
        vmaf_mean = datas['pooled_metrics']['vmaf']['mean']
        vmaf_harmonic_mean = datas['pooled_metrics']['vmaf']['harmonic_mean']
        for frame in datas['frames']:
            vmaf_scores.append(float(frame['metrics']['vmaf']))
            f_vmaf_score.write(f"{frame['frameNum']},{frame['metrics']['vmaf']}\n")
        vmaf_scores = np.array(vmaf_scores)
    return vmaf_scores

def generate_vmaf_result(original_raw_frames_dir, rec_dir, res_dir, width, height):
    vmaf_score_file = f'{res_dir}vmaf_score.log'
    if os.path.exists(vmaf_score_file):
        os.remove(vmaf_score_file)

    if not sync_frames(original_raw_frames_dir, rec_dir, res_dir, width, height):
        return np.array([])
    calculate_vmaf_score(rec_dir, 'updated_send', 'updated_recon')
    if not os.path.exists(f'{rec_dir}updated_recon_vmaf.json'):
        return np.array([])

    vmaf_scores = read_json_file(rec_dir, vmaf_score_file)

    updated_send_file_prefix = f'{rec_dir}updated_send'
    updated_rec_file_prefix = f'{rec_dir}updated_recon'
    os.system(f'rm {updated_send_file_prefix}.mp4')
    os.system(f'rm {updated_rec_file_prefix}.mp4')
    os.system(f'rm {updated_send_file_prefix}.yuv')
    os.system(f'rm {updated_rec_file_prefix}.yuv')

    return vmaf_scores

def decode_recv_video(cfg):
    re_extract_images = True
    root_dir = os.path.dirname(os.getcwd()) + "/"
    experiment_name = get_experiment_name(cfg)
    recv_dir = f"{root_dir}result/{experiment_name}/rec/"
    res_dir = f"{root_dir}result/{experiment_name}/res/"

    os.system("mkdir -p " + res_dir)

    recv_video_path = recv_dir + "recon.yuv"
    recv_raw_frames_dir = recv_dir + "raw_frames/"

    send_raw_frames_dir = root_dir + "send/" + cfg.data + "/"
    receive_correspoding_file = res_dir + "receive_correspoding_index.log"

    if re_extract_images:
        os.system("rm -rf " + recv_raw_frames_dir)
        os.system("mkdir -p " + recv_raw_frames_dir)
        # Extract all frames from recevied yuv file
        ffmpeg_command = f"{ffmpeg_path} -r {fps} -s {cfg.width}x{cfg.height} \
          									-i {recv_video_path} {recv_raw_frames_dir}/frame%d.png -y"
        os.system(ffmpeg_command)
    received_frame_cnt = len(os.listdir(recv_raw_frames_dir))
    if received_frame_cnt == 0:
        return [], [], np.array([]), []

    delay, overall_delay = calc_delay_framesize_rate(recv_dir, res_dir)
    drop_frames_index, receive_correspoding_send_index = scan_qrcode_fast(recv_raw_frames_dir, received_frame_cnt)
    print(f"Drop frames index: {drop_frames_index}")
    print(len(drop_frames_index))

    f_receive_correspoding = open(receive_correspoding_file, "w")
    for idx in range(len(receive_correspoding_send_index)):
        f_receive_correspoding.write(str(idx + 1) + "," + str(receive_correspoding_send_index[idx]) + "\n")
    f_receive_correspoding.close()
    if len(receive_correspoding_send_index) == 0:
        os.system("rm -rf " + recv_raw_frames_dir)
        return delay, drop_frames_index, np.array([]), overall_delay

    calculate_send2receive_index(res_dir, send_raw_frames_dir, receive_correspoding_send_index)

    vmaf_scores = generate_vmaf_result(send_raw_frames_dir, recv_dir, res_dir, cfg.width, cfg.height)

    os.system("rm -rf " + recv_raw_frames_dir)

    return delay, drop_frames_index, vmaf_scores, overall_delay

## Send and receive video
def start_process(cmd, error_log_file=None):
    if error_log_file:
        with open(error_log_file, 'w') as f:
            return subprocess.Popen(cmd, shell=True, stdin=subprocess.PIPE, stdout=f, stderr=f, preexec_fn=os.setsid)
    else:
        return subprocess.Popen(cmd, shell=True, stdin=subprocess.PIPE, preexec_fn=os.setsid)

def kill_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass

def generate_tail_result(data, ratio):
    data.sort()
    data_len = len(data)
    tail_data = data[int(data_len * (1 - ratio)):]
    mean_tail_data = np.mean(tail_data)
    return mean_tail_data

def extract_deadline_aware_rtx_events(recv_dir):
    send_log_file = os.path.join(recv_dir, "send.log")
    summary_file = os.path.join(recv_dir, "deadline_aware_rtx_summary.log")
    events = []

    if not os.path.exists(send_log_file):
        return events

    with open(send_log_file, "r") as f:
        for line in f:
            if "DeadlineAwareRTX suppress" in line:
                events.append(line.strip())

    with open(summary_file, "w") as f:
        f.write(f"suppressed_rtx_count,{len(events)}\n")
        for event in events:
            f.write(event + "\n")

    return events


def extract_experiment_packet_loss_events(recv_dir):
    send_log_file = os.path.join(recv_dir, "send.log")
    summary_file = os.path.join(recv_dir, "experiment_packet_loss_summary.log")
    events = []

    if not os.path.exists(send_log_file):
        return events

    with open(send_log_file, "r") as f:
        for line in f:
            if "ExperimentPacketLoss drop" in line:
                events.append(line.strip())

    with open(summary_file, "w") as f:
        f.write(f"dropped_media_packets,{len(events)}\n")
        for event in events:
            f.write(event + "\n")

    return events


def bool_flag(value):
    return "true" if bool(value) else "false"


def get_experiment_name(cfg):
    if hasattr(cfg, "run_tag") and cfg.run_tag:
        return f"{cfg.data}_{cfg.run_tag}"
    return cfg.data


def build_fake_network_fieldtrial(cfg):
    fake_network_items = []

    if cfg.fake_network_queue_length_packets > 0:
        fake_network_items.append(
            f"queue_length_packets:{cfg.fake_network_queue_length_packets}"
        )
    if cfg.fake_network_delay_ms > 0:
        fake_network_items.append(f"queue_delay_ms:{cfg.fake_network_delay_ms}")
    if cfg.fake_network_delay_stddev_ms > 0:
        fake_network_items.append(
            "delay_standard_deviation_ms:"
            f"{cfg.fake_network_delay_stddev_ms}"
        )
    if cfg.fake_network_link_capacity_kbps > 0:
        fake_network_items.append(
            f"link_capacity_kbps:{cfg.fake_network_link_capacity_kbps}"
        )
    if cfg.fake_network_loss_percent > 0:
        fake_network_items.append(
            f"loss_percent:{cfg.fake_network_loss_percent}"
        )
    if cfg.fake_network_allow_reordering:
        fake_network_items.append("allow_reordering:true")
    if cfg.fake_network_avg_burst_loss_length > 0:
        fake_network_items.append(
            "avg_burst_loss_length:"
            f"{cfg.fake_network_avg_burst_loss_length}"
        )
    if cfg.fake_network_packet_overhead > 0:
        fake_network_items.append(
            f"packet_overhead:{cfg.fake_network_packet_overhead}"
        )

    if not fake_network_items:
        return DEFAULT_FORCE_FIELDTRIALS

    network_cfg = ",".join(fake_network_items)
    return (
        DEFAULT_FORCE_FIELDTRIALS
        + f"WebRTC-FakeNetworkSendConfig/{network_cfg}/"
        + f"WebRTC-FakeNetworkReceiveConfig/{network_cfg}/"
    )

def send_and_recv_video(cfg):
    root_dir = os.path.dirname(os.path.dirname(os.getcwd())) + "/"
    experiment_name = get_experiment_name(cfg)

    client_bin = root_dir + "out/Default/peerconnection_localvideo"
    send_bin = root_dir + "out/Default/peerconnection_localvideo"
    
    server_ip = cfg.server_ip
    port = cfg.server_port

    recv_dir = f"{root_dir}my_experiment/result/{experiment_name}/rec/"
    recv_file = f"{recv_dir}recon.yuv"
    send_video_path = f"{root_dir}my_experiment/data/{cfg.data}_qrcode.yuv"
    force_fieldtrials = build_fake_network_fieldtrial(cfg)
    quoted_force_fieldtrials = shlex.quote(force_fieldtrials)

    server_command = f"{root_dir}out/Default/peerconnection_server --port {port} &"
    send_command = f"{send_bin} --file {send_video_path} --height {cfg.height}\
                                --width {cfg.width} --fps {fps}\
                                --server {server_ip} --port {port}\
                                --enable_mae={bool_flag(cfg.enable_mae)} --disable_frame_drop={bool_flag(cfg.disable_frame_drop)}\
                                --codec_choose {cfg.codec_choose}\
                                --enable_deadline_aware_rtx={bool_flag(cfg.enable_deadline_aware_rtx)}\
                                --target_latency_ms {cfg.target_latency_ms}\
                                --late_rtx_guard_ms {cfg.late_rtx_guard_ms}\
                                --important_packet_extra_slack_ms {cfg.important_packet_extra_slack_ms}\
                                --experiment_packet_loss_percent {cfg.experiment_packet_loss_percent}\
                                --force_fieldtrials {quoted_force_fieldtrials}"
    recv_command = f"{client_bin} --recon {recv_file} --server {server_ip} --port {port}\
                                --force_fieldtrials {quoted_force_fieldtrials}"

    print(f"Using force_fieldtrials: {force_fieldtrials}")

    os.system("mkdir -p " + recv_dir)

    server_process = start_process(server_command)
    time.sleep(1)

    recv_process = start_process(recv_command, recv_dir + "recv.log")
    time.sleep(1)

    send_process = start_process(send_command, recv_dir + "send.log")
    send_process.wait()

    kill_process(recv_process)
    kill_process(server_process)
    deadline_aware_rtx_events = extract_deadline_aware_rtx_events(recv_dir)
    experiment_packet_loss_events = extract_experiment_packet_loss_events(recv_dir)

    delay, drop_frames_index, vmaf_scores, overall_delay = decode_recv_video(cfg)
    delay = np.array(delay)
    vmaf_scores = np.array(vmaf_scores)
    overall_delay = np.array(overall_delay)
    if (
        len(delay) == 0
        or len(overall_delay) == 0
        or len(vmaf_scores) < cfg.min_eval_vmaf_frames
    ):
        print(f"----------- Current result for {cfg.data} is: ---------------")
        print("Experiment did not yield enough decoded frames for full metrics.")
        print(
            f"VMAF frames available: {len(vmaf_scores)} "
            f"(minimum required: {cfg.min_eval_vmaf_frames})"
        )
        print("Drop frames count: ", len(drop_frames_index))
        print("Experiment dropped media packets: ", len(experiment_packet_loss_events))
        print("Suppressed RTX count: ", len(deadline_aware_rtx_events))
        return

    avg_delay = np.mean(delay)
    avg_vmaf = np.mean(vmaf_scores)
    avg_overall_delay = np.mean(overall_delay)
    
    print(f"----------- Current result for {cfg.data} is: ---------------")
    print(f"Average Delay: {avg_delay}, Tail 10% Delay: {generate_tail_result(delay.tolist(), 0.1)}")
    print(f"Average Overall Delay: {avg_overall_delay}, Tail 10% Overall Delay: {generate_tail_result(overall_delay.tolist(), 0.1)}")
    print("Average VMAF: ", avg_vmaf)
    print("Drop frames count: ", len(drop_frames_index))
    print("Experiment dropped media packets: ", len(experiment_packet_loss_events))
    print("Suppressed RTX count: ", len(deadline_aware_rtx_events))

## Show figure
def show_multi_plot_fig(files, x_indexes, y_indexes, labels, x_label, y_label, fig_file, start_index = 0, end_index = 10000):
    if len(files) != len(x_indexes) or len(files) != len(y_indexes):
        print("Please pass filename, x_indexes, y_indexes and lable for both file!")
        return

    colors = ['r', 'g', 'b', 'c', 'm', 'y']
    plt.figure(figsize = (16, 8))
    plt.xlabel(x_label, fontsize = 14)
    plt.ylabel(y_label, fontsize = 14)

    for idx in range(len(files)):
        file = files[idx]
        if not os.path.exists(file):
            continue

        data = []
        data_index = []

        with open(file, "r") as f:
            for lines in f.readlines():
                line = lines.split(",")
                value = float(line[y_indexes[idx]])
                if value > 0:
                    data_index.append(int(line[x_indexes[idx]]))
                    data.append(float(value))
        color = colors[idx]
        plt.plot(data_index[start_index:end_index], data[start_index:end_index], label = labels[idx], color = color)

    plt.legend()
    plt.grid()
    plt.savefig(fig_file, bbox_inches = 'tight', pad_inches = 0.1)

def show_experiment_fig(data_file, fig_file, x_index, y_index, label, x_label, start_index = 0, end_index = 10000):
    data = []
    data_index = []

    if not os.path.exists(data_file):
        return
    with open(data_file, "r") as f:
        for lines in f.readlines():
            line = lines.split(",")
            value = float(line[y_index])
            if value > 0:
                data_index.append(int(line[x_index]))
                data.append(float(value))

    plt.figure(figsize = (16, 8))
    plt.xlabel(x_label, fontsize = 14)
    plt.ylabel(label, fontsize = 14)
    plt.plot(data_index[start_index:end_index], data[start_index:end_index], label = label)
    plt.legend()
    plt.grid()
    plt.savefig(fig_file, bbox_inches = 'tight', pad_inches = 0.1)

def show_fig(cfg):
    experiment_name = get_experiment_name(cfg)
    fig_dir = f"../result/{experiment_name}/fig/"
    os.system("rm -rf " + fig_dir)
    os.system("mkdir -p " + fig_dir)

    res_dir = f"../result/{experiment_name}/res/"
    vmaf_log_file = res_dir + "vmaf_score.log"
    frame_size_file = res_dir + "frame_size.log"
    rate_file_with_frame_index = res_dir + "rate_with_frame_index.log"
    overall_delay_file = res_dir + "overall_delay.log"

    show_experiment_fig(vmaf_log_file, fig_dir + "/vmaf.png", 0, 1, "VMAF", "frame_index")
    show_experiment_fig(overall_delay_file, fig_dir + "/overall_delay.png", 0, 1, "Overall Delay(ms)", "Frame Index", 5)

    files = [rate_file_with_frame_index, frame_size_file]
    x_indexes = [0, 0]
    y_indexes = [2, 4]
    labels = ["Rate", "FrameSize"]
    show_multi_plot_fig(files, x_indexes, y_indexes, labels, "frame_index", "Rate(kbps)", fig_dir + "/rate_frame_size.png", 1)

def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--option", type=str)
    parser.add_argument("--data", type=str)
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--server_ip", type=str)
    parser.add_argument("--server_port", type=str)
    parser.add_argument("--enable_mae", type=int, default=1)
    parser.add_argument("--disable_frame_drop", type=int, default=0)
    parser.add_argument("--codec_choose", type=int, default=0)
    parser.add_argument("--enable_deadline_aware_rtx", type=int, default=0)
    parser.add_argument("--target_latency_ms", type=int, default=180)
    parser.add_argument("--late_rtx_guard_ms", type=int, default=20)
    parser.add_argument("--important_packet_extra_slack_ms", type=int, default=40)
    parser.add_argument("--experiment_packet_loss_percent", type=int, default=0)
    parser.add_argument("--fake_network_queue_length_packets", type=int, default=0)
    parser.add_argument("--fake_network_delay_ms", type=int, default=0)
    parser.add_argument("--fake_network_delay_stddev_ms", type=int, default=0)
    parser.add_argument("--fake_network_link_capacity_kbps", type=int, default=0)
    parser.add_argument("--fake_network_loss_percent", type=int, default=0)
    parser.add_argument("--fake_network_allow_reordering", type=int, default=0)
    parser.add_argument("--fake_network_avg_burst_loss_length", type=int, default=0)
    parser.add_argument("--fake_network_packet_overhead", type=int, default=0)
    parser.add_argument("--run_tag", type=str, default="")
    parser.add_argument("--min_eval_vmaf_frames", type=int, default=20)

    return parser.parse_args()

if __name__ == "__main__":
    cfg = parse_args()
    if cfg.option == "gen_send_video":
        overlay_qrcode_to_video(cfg)
    elif cfg.option == "send_and_recv":
        send_and_recv_video(cfg)
    elif cfg.option == "show_fig":
        show_fig(cfg)
    else:
        print("invalid option")
