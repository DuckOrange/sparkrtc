#!/bin/bash
width=1920
height=1080

# Need to customize ip and port
# IMPORTANT: Change server_ip to your machine's public IP address
ip="YOUR PUBLIC IP ADDRESS"
port="8888"

# Modify this if you want to disable MAE
enable_mae=1
disable_frame_drop=1
codec_choose=0
enable_deadline_aware_rtx=0
target_latency_ms=180
late_rtx_guard_ms=20
important_packet_extra_slack_ms=40
experiment_packet_loss_percent=0
fake_network_queue_length_packets=0
fake_network_delay_ms=0
fake_network_delay_stddev_ms=0
fake_network_link_capacity_kbps=0
fake_network_loss_percent=0
fake_network_allow_reordering=0
fake_network_avg_burst_loss_length=0
fake_network_packet_overhead=0
run_tag=""

usage() {
	echo "[Usage] $0 [-i <video_name>] [-p <program_name>]" 1>&2;
	echo "[Usage] The optional programs contain: gen_send_video and send_and_recv"
	echo "[Usage] The default size is 1920x1080, can modified by [-s <{width}x{height}]"
	echo "[Usage] Optional tuning: [-c <codec_choose>] [-e <0|1>] [-t <target_latency_ms>] [-g <late_rtx_guard_ms>] [-a <important_packet_extra_slack_ms>] [-l <experiment_packet_loss_percent>]"
	echo "[Usage] Fake network: [-q <queue_packets>] [-d <delay_ms>] [-j <delay_stddev_ms>] [-b <capacity_kbps>] [-n <loss_percent>] [-r <0|1>] [-u <avg_burst_loss_length>] [-o <packet_overhead_bytes>]"
	echo "[Usage] Result tagging: [-k <run_tag>]"
	echo "[Usage] For example: $0 -i video_0a86 -p send_and_recv -s 1280x720"
	exit 1;
}

while getopts ":i:p:s:c:e:t:g:a:l:q:d:j:b:n:r:u:o:k:" opt; do
  case "${opt}" in
    i)
      video_name=${OPTARG}
      ;;
    p)
      p=${OPTARG}
      if [ $p == "send_and_recv" ] || [ $p == "gen_send_video" ]; then
        run_program=${p}
      else
        usage
      fi
      ;;
    s)
      s=${OPTARG}
      s=(${s//x/ })
      width=${s[0]}
      height=${s[1]}
      ;;
    c)
      codec_choose=${OPTARG}
      ;;
    e)
      enable_deadline_aware_rtx=${OPTARG}
      ;;
    t)
      target_latency_ms=${OPTARG}
      ;;
    g)
      late_rtx_guard_ms=${OPTARG}
      ;;
    a)
      important_packet_extra_slack_ms=${OPTARG}
      ;;
    l)
      experiment_packet_loss_percent=${OPTARG}
      ;;
    q)
      fake_network_queue_length_packets=${OPTARG}
      ;;
    d)
      fake_network_delay_ms=${OPTARG}
      ;;
    j)
      fake_network_delay_stddev_ms=${OPTARG}
      ;;
    b)
      fake_network_link_capacity_kbps=${OPTARG}
      ;;
    n)
      fake_network_loss_percent=${OPTARG}
      ;;
    r)
      fake_network_allow_reordering=${OPTARG}
      ;;
    u)
      fake_network_avg_burst_loss_length=${OPTARG}
      ;;
    o)
      fake_network_packet_overhead=${OPTARG}
      ;;
    k)
      run_tag=${OPTARG}
      ;;
    *)
      usage
      ;;
  esac
done
shift $((OPTIND-1))

if [ -z "${video_name}" ] || [ -z "${run_program}" ]; then
    usage
fi

if [ $run_program == "gen_send_video" ]; then
	python3 process_video_qrcode.py --option=gen_send_video --data=$video_name --height=$height --width=$width
elif [ $run_program == "send_and_recv" ]; then
  # Run sender and receiver
  python3 process_video_qrcode.py --option=send_and_recv --data=$video_name --height=$height\
                                  --width=$width --server_ip=$ip --server_port=$port\
                                  --enable_mae=$enable_mae --disable_frame_drop=$disable_frame_drop\
                                  --codec_choose=$codec_choose\
                                  --enable_deadline_aware_rtx=$enable_deadline_aware_rtx\
                                  --target_latency_ms=$target_latency_ms\
                                  --late_rtx_guard_ms=$late_rtx_guard_ms\
                                  --important_packet_extra_slack_ms=$important_packet_extra_slack_ms\
                                  --experiment_packet_loss_percent=$experiment_packet_loss_percent\
                                  --fake_network_queue_length_packets=$fake_network_queue_length_packets\
                                  --fake_network_delay_ms=$fake_network_delay_ms\
                                  --fake_network_delay_stddev_ms=$fake_network_delay_stddev_ms\
                                  --fake_network_link_capacity_kbps=$fake_network_link_capacity_kbps\
                                  --fake_network_loss_percent=$fake_network_loss_percent\
                                  --fake_network_allow_reordering=$fake_network_allow_reordering\
                                  --fake_network_avg_burst_loss_length=$fake_network_avg_burst_loss_length\
                                  --fake_network_packet_overhead=$fake_network_packet_overhead\
                                  --run_tag=$run_tag
  # Generate result figures
  python3 process_video_qrcode.py --option=show_fig --data=$video_name
fi
