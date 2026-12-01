# The machine and its measured limits

| Part | Value | Why it matters |
|---|---|---|
| GPU | ASUS Dual RTX 5060 Ti **16 GB** (Blackwell, sm_120), 448 GB/s, Performance BIOS mode | Everything that fits here is fast; everything that doesn't is the main bottleneck |
| Usable VRAM | ~16311 MiB total; ~13 MiB used at idle (desktop runs on the iGPU) | Moving the desktop to the iGPU recovered ~1 GB — the single biggest VRAM win ever |
| CPU | Ryzen 5 5600G (Cezanne APU) | Limits PCIe to Gen 3 |
| PCIe link | **PCIe 3.0 x8 ≈ 7.9 GB/s** (`LnkSta` shows 2.5 GT/s at idle = power saving, rises to Gen 3 under load) | Half of what guides assume. MoE experts kept in RAM travel through here on every prefill batch |
| Motherboard | Gigabyte A520M DS3H — one real x16 slot | Dual-GPU needs a different build |
| RAM | 2×32 GB DDR4-3200 CL22, dual channel, **61 GB visible to the OS** (`free -g` total; earlier recorded as ~59 GB usable) | ~40 GB/s practical bandwidth for experts read from RAM |
| iGPU carve-out | 2048 MiB (tested 512 MiB: no difference in results) | Not a lever |
| Disk | 469 GB NVMe (root). HDD at /mnt/hdd is not used for models | Models are deleted when dropped; measurements stay in this KB |
| Driver / CUDA | 595.91.07 per notes 2026-09-25 / 2026-10-02 (`nvidia-smi` on 2026-11-30 reports 595.99.02; 580.159.03 was an older reading, superseded), CUDA 13.x; nvcc at `/usr/local/cuda/bin/nvcc` (not in PATH) | Needed for every llama.cpp rebuild |
| PSU | Corsair CX750 | |
| Thermals | ~70 °C gaming, peaks 78–80 °C | No throttling seen |

## Limits learned the hard way

- **VRAM is allocated in stages.** Weights at load, then KV / recurrent-state / compute buffers at context creation, then scratch memory *during* the first real request (argsort, cuBLAS handles, image encoding, DFlash selector). A config can load with 500 MiB free and still die on the first long prompt.
- **Host RAM is a second wall for MoE offload.** With large MoE models in page cache, any extra RAM use (bigger context buffers, browser) evicts expert pages → the server reads its own weights from swap/NVMe → generation can drop 3× with no error. Always check `free -g` (used) and `VmSwap` of llama-server before and after a run.
- **Recycle swap only with the server dead.** `swapoff -a && swapon -a` while the model is loaded makes the next measurement worse.
- **Wait for the driver to release VRAM** before relaunching (see [method.md](method.md)).

## Hardware plans (not done)

- Considered: Intel Arc Pro B65 32 GB (would lose CUDA for the vision/PyTorch track).
- Considered (Nov 2026): a used RTX 3090 24 GB as a *second* card.
- Criterion: buy hardware to run the models already in use better, not to chase the newest model.
