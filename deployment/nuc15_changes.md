# Changes to nuc15

This file lists each change on `nuc15` (ASUS NUC 15 Pro+, Ubuntu Server 26.04.1 LTS) and how to undo it. Write the date for each change.

Access during the setup: a temporary SSH helper (not committed) with the vault entries `NUC15 SSH in LAN` and `NUC15 SUDO`.

## System changes

| Date | Change | Why | Undo |
| --- | --- | --- | --- |
| 2026-10-26 | Add the user `nestor` to the group `render` (`sudo usermod -aG render nestor`) | The NPU (`/dev/accel/accel0`) and the GPU (`/dev/dri/renderD128`) are readable only by the group `render` | `sudo gpasswd -d nestor render` |
| 2026-10-26 | Wipe the USB drive `/dev/sda` (the Ubuntu installer stick, label `UBUNTU-SERV`). Make one GPT partition, ext4, label `nas`, UUID `6be85aa9-a86c-4fe9-99a5-140a2e1474b2` | NAS storage. The owner confirmed the wipe. | Not reversible. To make an installer again, write an Ubuntu Server image to the drive. |
| 2026-10-26 | Add a line to `/etc/fstab`: the drive mounts at `/mnt/nas` (`nofail`, 10 s device timeout). Backup: `/etc/fstab.bak-voicecode-20261026` | Mount at boot; the NUC boots also without the drive | `sudo umount /mnt/nas`, then `sudo cp /etc/fstab.bak-voicecode-20261026 /etc/fstab` and `sudo systemctl daemon-reload` |
| 2026-10-26 | Make `/mnt/nas`, owner `nestor:nestor`, mode 0775 | Mount point | `sudo rmdir /mnt/nas` (after umount) |
| 2026-10-26 | Install Samba: `apt-get install --no-install-recommends samba`. New packages: `samba samba-common samba-common-bin samba-libs libldb2 libtalloc2 libtdb1 libtevent0t64 libwbclient0 libcups2t64 liburing2 libavahi-client3 libavahi-common3 libavahi-common-data` | SMB share for Windows | `sudo apt-get purge samba samba-common samba-common-bin samba-libs` then `sudo apt-get autoremove --purge` |
| 2026-10-26 | Change `/etc/samba/smb.conf`: in `[global]`, guest mapping, `hosts allow = 192.168.100.0/24 127.0.0.1`, SMB2 minimum, no NetBIOS; new share `[nas]` (path `/mnt/nas`, guest only, read-write, files owned by `nestor`). Backup: `/etc/samba/smb.conf.bak-voicecode-20261026` | Anonymous access from the LAN, as the owner asked | `sudo cp /etc/samba/smb.conf.bak-voicecode-20261026 /etc/samba/smb.conf`, then `sudo systemctl restart smbd` |
| 2026-10-26 | `smbd` is enabled and runs (ports 445, 139). `nmbd` is disabled and stopped | Share service; no NetBIOS name service | `sudo systemctl disable --now smbd`; `sudo systemctl enable --now nmbd` |
| 2026-10-26 | Replace the anonymous access with a login. `smbpasswd -a nestor`: the Samba password of `nestor` is the SSH password (vault entry `NUC15 SSH in LAN`). In `smb.conf`: `map to guest = Never` in the Voice Code part of `[global]`; `[nas]` has `guest ok = no`, `valid users = nestor` | Windows 10 and 11 refuse anonymous SMB access by default | `sudo smbpasswd -x nestor`; restore the backup of `smb.conf` |

| 2026-10-27 | Install `wsdd` and `wsdd-server` (`apt-get install --no-install-recommends`). The service `wsdd-server` is enabled and runs (UDP 3702, TCP 5357) | Windows Explorer finds devices with WS-Discovery; without it, nuc15 is not in "Network" | `sudo systemctl disable --now wsdd-server`, then `sudo apt-get purge wsdd-server wsdd` |

| 2026-10-27 | New file `/etc/systemd/resolved.conf.d/voicecode-lan-names.conf`: `LLMNR=yes`, `MulticastDNS=yes` | Windows resolves the bare name `nuc15` with LLMNR; Explorer opens the discovered device by that name | `sudo rm /etc/systemd/resolved.conf.d/voicecode-lan-names.conf`, then `sudo systemctl restart systemd-resolved` |
| 2026-10-27 | New file `/etc/systemd/network/10-netplan-wlo1.network.d/voicecode-mdns.conf`: `MulticastDNS=yes` for the Wi-Fi link | mDNS on the link: `nuc15.local` | `sudo rm -r /etc/systemd/network/10-netplan-wlo1.network.d`, then `sudo networkctl reload` |

| 2026-10-27 | The owner installed Docker: `apt-get install -y docker.io docker-compose-v2 docker-buildx` (docker.io 29.1.3, Compose 2.40.3, buildx 0.30.1, with containerd and runc). The user `nestor` is in the group `docker`. The service `docker` is enabled | The containers of Voice Code (DESIGN.md, section 9) | `sudo apt-get purge docker.io docker-compose-v2 docker-buildx containerd runc`, `sudo gpasswd -d nestor docker`, `sudo rm -rf /var/lib/docker` (deletes all images) |

The firewall (`ufw`) is inactive. It was not changed.

Check from Windows on 2026-10-27: `nuc15` (LLMNR) and `nuc15.local` (mDNS) resolve to 192.168.100.209; `net view \\nuc15` lists the share.

- Windows: open `\\192.168.100.209\nas`, user `nestor`, the SSH password. A test from Windows wrote, listed and deleted a file.
- Samba keeps its own password. If the Linux password of `nestor` changes, run `sudo smbpasswd nestor` with the new password.
- 2026-10-27: the stock part of the Ubuntu `smb.conf` set `map to guest = bad user` later in `[global]` (line 111). It is changed to `map to guest = never`: else Windows logs in with the Windows account, gets a guest session and blocks it, instead of asking for the login. Undo: restore the backup of `smb.conf`.

## Voice Code on nuc15 (user files, no system change)

| Date | Item | Undo |
| --- | --- | --- |
| 2026-10-27 | `~/repos/personal_workspace`: pulled to the new structure. The submodule URLs use SSH (`git config submodule.<path>.url git@github.com:...` in the clone only). `projects/voice_code`, `maya` and `vaults/vault-voice_code` are on the branch `main`, for the launcher. | `git config --unset submodule.<path>.url` |
| 2026-10-28 | `~/repos/personal_workspace/maya/tools/auth/.venv`: made with the `uv` of the benchmark folder (`uv venv --seed`), because the host has no `python3.14-venv`. | Delete the folder |
| 2026-10-28 | The clone is enrolled in `vault-voice_code` as `nuc15`: plain key file `vaults/vault-voice_code/clone.nuc15.key` (mode 600). | `run.sh --vault-home vaults/vault-voice_code unenrol-and-rotate-master-key nuc15` in a trusted clone; delete the key file |
| 2026-10-28 | `~/repos/claude-code/personal_workspace-01`: the working repository of Claude (CLAUDE_REPO), a clone of `personal_workspace` with an HTTPS remote. | Delete the folder |
| 2026-10-28 | `~/repos/personal_workspace/projects/voice_code/.env`: `CLAUDE_REPO`. | Delete the file |
| 2026-10-28 | Docker images `voice-code-server` and `voice-code-client`, built by the launchers. | `docker image rm voice-code-server voice-code-client` |
| 2026-12-06 | Clones `~/repos/gustaw_voice_code` (branch `ADR-20261115-service_split`) and `~/repos/vaults/vault-gustaw_voice_code`. | Delete the folders |
| 2026-12-06 | `install.sh` of gustaw_vaultkeeper with `vault-gustaw_voice_code` in its configuration: the drop-in of `gustaw-vaultkeeper.service` mounts the vault; `vaultkeeper-nuc15` is enrolled in the vault (key file `clone.vaultkeeper-nuc15.key`); `nestor` is in the group `gustaw`. | Remove the vault from `deployment_nuc15/gustaw_vaultkeeper/config/vaultkeeper.yaml` and run `install.sh` again; unenrol `vaultkeeper-nuc15` in a trusted clone |
| 2026-12-06 | Deploy of gustaw_voice_code with `deploy.sh`: the deploy folder `~/containers/gustaw_voice_code`, the folders `gustaw_voice_code` in `.config`, `.local/state` and `.cache` of `gustaw`, the image `gustaw_voice_code`, the container `gustaw_voice_code`. The output of the first deploy is in `/tmp/gustaw_voice_code-deploy.log`. | `docker compose --project-directory ~/containers/gustaw_voice_code down`; `docker image rm gustaw_voice_code:latest`; delete the folders |

## NAS content

| Path | Content |
| --- | --- |
| `/mnt/nas/voice_samples/` | The same text with Piper medium and high voices, English and Polish (WAV). |
| `/mnt/nas/models/` | Bielik-1.5B and Bielik-4.5B v3 Instruct (Hugging Face format), from the repair tests. The copies on the root disk were deleted on 2026-10-28. |
| `/mnt/nas/test_audio/` | The car noise sample (Prius). |

## Benchmark files (removed)

From 2026-10-26 to 2026-10-28, the benchmarks used `~/repos/personal_workspace/projects/voice_code/.local_assets/bench/` (58 GB): `uv`, venvs, local GPU and NPU drivers, models, caches and results. The libraries also wrote `~/.cache/ze_intel_npu_cache`, `~/.cache/neo_compiler_cache`, `~/.cache/Microsoft`, `~/intel` and `~/.local/share/uv`.

On 2026-10-28 all of these were deleted, also the Docker image `hello-world` and the old Docker build cache (the cache of the last builds stays, about 4 GB). The results are in the SDD (PRD, section 3; [#4](https://github.com/npstash/voice_code/issues/4), [#5](https://github.com/npstash/voice_code/issues/5), [#6](https://github.com/npstash/voice_code/issues/6)). The vault tool venv in `maya/tools/auth/.venv` stays: it does not use the deleted files.

## Notes

- The NPU firmware comes from the Ubuntu package `linux-firmware-intel-misc` (version 20260219). The firmware package of the NPU driver (`intel-fw-npu`) is not installed.
- No process of the benchmarks runs now. No service or scheduled task was added.
