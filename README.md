# SparkRTC Course Project Submission

## Project title

Frame-Aware Latency-First Recovery for SparkRTC in Weak Networks

## Submission contents

This submission contains:

- the modified SparkRTC source files for the sender-side recovery algorithm
- the experiment scripts used to reproduce the weak-network evaluation

## Main contribution

The core contribution is a **sender-side frame-aware, deadline-aware retransmission policy** for SparkRTC.

Instead of retransmitting every lost packet whenever a NACK arrives, the sender estimates whether the repair can still arrive in time. If the packet or frame is already too late, the retransmission is suppressed so that bandwidth can be used for fresher frames.

## Core implementation files

Main algorithm:

- `modules/rtp_rtcp/source/rtp_sender.cc`
- `modules/rtp_rtcp/source/rtp_sender.h`
- `modules/rtp_rtcp/source/rtp_packet_history.cc`
- `modules/rtp_rtcp/source/rtp_packet_history.h`
- `modules/rtp_rtcp/source/rtp_sender_egress.cc`

Runtime parameters and integration:

- `examples/peerconnection/localvideo/flag_defs.h`
- `examples/peerconnection/localvideo/main_mac.cc`
- `examples/peerconnection/localvideo/linux/main.cc`
- `rtc_base/helpers.cc`
- `rtc_base/helpers.h`

Experiment scripts:

- `my_experiment/code/process_video_qrcode.py`
- `my_experiment/code/run.sh`

Recommended supporting files also included:

- `examples/peerconnection/localvideo/conductor.cc`
- `modules/rtp_rtcp/source/rtp_sender_unittest.cc`
- `examples/BUILD.gn`
- `modules/video_coding/codecs/h264/h264_decoder_impl.cc`

## What was added

### 1. Deadline-aware RTX suppression

Implemented in `rtp_sender.cc`.

Added:

- RTT warmup gating
- important-packet protection
- late-first-RTX gating
- hopeless-frame suppression
- sender-side suppression logging

### 2. Packet retransmission history support

Implemented in `rtp_packet_history.cc/.h`.

Added:

- packet retransmission count query
- support for distinguishing first retransmission from repeated retransmission

### 3. Experiment-only packet loss injection

Implemented in `rtp_sender_egress.cc`.

Added:

- deterministic media-packet dropping for weak-network testing
- protection for keyframe / important packets

### 4. Experiment parameter flags

Integrated through:

- `flag_defs.h`
- `main_mac.cc`
- `linux/main.cc`
- `helpers.cc/.h`

Added flags:

- `codec_choose`
- `enable_deadline_aware_rtx`
- `target_latency_ms`
- `late_rtx_guard_ms`
- `important_packet_extra_slack_ms`
- `experiment_packet_loss_percent`

### 5. Experiment pipeline

Implemented in `process_video_qrcode.py` and `run.sh`.

Added:

- fake-network configuration
- run tagging
- suppressed RTX counting
- experiment packet-loss counting
- QR detection robustness fixes
- frame synchronization fix
- minimum VMAF evaluation threshold
- ffmpeg-based VMAF evaluation

## Experimental branches used in the paper

- `Baseline`: original SparkRTC sender
- `Quality-Preserving`: conservative branch with important-packet protection and RTT warmup gating
- `Latency-First`: full frame-aware deadline-aware branch with tighter latency budget

## How to run

Example entry point:

```bash
cd my_experiment/code
bash run.sh -i Lecture_short -p send_and_recv
```

More advanced experiments can use:

```bash
bash run.sh -i Lecture_short -p send_and_recv -e 1 -t 210 -d 30 -b 2200 -n 2
```

Where:

- `-e 1` enables deadline-aware RTX
- `-t 210` sets the latency budget
- `-d 30` sets fake-network delay
- `-b 2200` sets link capacity
- `-n 2` sets random loss percentage

