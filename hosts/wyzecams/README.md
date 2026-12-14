# Wyze cams (Thingino)

Three Wyze Cam v2 (Ingenic T20, `rtl8189ftv` wifi) running Thingino, on the IoT VLAN and feeding Frigate on
yoga-node (`hosts/yoga-node/frigate/config.yml`). Nothing here is deployed by CI; it is a record, installed
by hand over SSH. The workstation's `~/.ssh/config` has `wyze1`/`wyze2`/`wyze3` (user root, key
`id_WyzeCamRoot`). They can't be reached while the PIA VPN is on.

| Alias | Frigate camera | IP |
|---|---|---|
| `wyze1` | `wyzecam1` | 10.10.10.198 |
| `wyze2` | `wyzecam2` | 10.10.10.111 |
| `wyze3` | `wyzecam3` | 10.10.10.226 |

## Remote logging

The cams keep logs only in RAM, so a freeze and the power-cycle that fixes it wipe the evidence. Each cam
also sends its syslog to yoga-node, which writes it to `/var/log/wyze/<camera>.log`
(`hosts/yoga-node/rsyslog-wyze.conf`). It takes three pieces:

1. **Router** (`ssh gateway`): rule `wyze_syslog`, "Allow-Wyze-syslog-to-yoga-node", which allows UDP 514
   from the three cam IPs to 192.168.1.249. The IoT zone may not otherwise start connections to the LAN.
   ```sh
   uci set firewall.wyze_syslog=rule
   uci set firewall.wyze_syslog.name='Allow-Wyze-syslog-to-yoga-node'
   uci set firewall.wyze_syslog.src='iot'
   uci add_list firewall.wyze_syslog.src_ip='10.10.10.198'
   uci add_list firewall.wyze_syslog.src_ip='10.10.10.111'
   uci add_list firewall.wyze_syslog.src_ip='10.10.10.226'
   uci set firewall.wyze_syslog.dest='lan'
   uci set firewall.wyze_syslog.dest_ip='192.168.1.249'
   uci set firewall.wyze_syslog.proto='udp'
   uci set firewall.wyze_syslog.dest_port='514'
   uci set firewall.wyze_syslog.target='ACCEPT'
   uci commit firewall && /etc/init.d/firewall reload
   # Roll back: uci delete firewall.wyze_syslog && uci commit firewall && /etc/init.d/firewall reload
   ```
2. **yoga-node**: rsyslog with `rsyslog-wyze.conf` and `logrotate-wyze` (install commands in that file).
3. **Each cam**: Thingino's own remote-logging setting (the same one as the web UI's syslog page). `local`
   keeps the in-RAM copy for `logread`. Then the kernel-message forwarder, because their busybox has no
   `klogd`:
   ```sh
   ssh wyze1 'jct /etc/thingino.json set rsyslog.host 192.168.1.249 && jct /etc/thingino.json set rsyslog.enabled true && jct /etc/thingino.json set rsyslog.local true && /etc/init.d/S01syslogd restart'
   ssh wyze1 'cat > /etc/init.d/S02kmsglog && chmod 755 /etc/init.d/S02kmsglog && /etc/init.d/S02kmsglog start' < hosts/wyzecams/S02kmsglog
   ```
   A firmware upgrade may reset `/etc`, so check both after one.

Read the logs: `ssh yoga-node 'tail -f /var/log/wyze/wyzecam1.log'`. A freeze shows up as the log simply
stopping. Look at the last lines before the gap.

## Known issues

- **Saving streamer settings in the web UI can leave `prudynt` stopped** (RTSP refused, preview broken).
  Fix: `ssh wyzeN /etc/init.d/S31prudynt start`.
- **`WyzeCamN.local` can stop resolving after a reboot.** Thingino's mDNS responder (`mdnsd`,
  `/etc/init.d/S50mdnsd`) can start before wlan0 has its DHCP address. It keeps running and joins the
  multicast group, but it never answers for the cam's name. Seen on Wyze 2 on 2026-12-14, about 2 s after
  the wifi link came up. Fix: `ssh wyzeN /etc/init.d/S50mdnsd restart`. Check from Windows with
  `Resolve-DnsName WyzeCamN.local`.
- **2026-12-06: whole-camera freezes.** Wyze 1 and 2 stopped at about 12:17 in the same minute and left the
  wifi. Wyze 3 stopped at about 14:19 but stayed associated without answering. A power-cycle cleared it.
  The cause is unknown, which is why remote logging was added.
- Wyze 1 and 3 face out a window from inside. Their audio is off (`mic_enabled` and stream `audio_enabled`
  are false), and they need `hflip`/`vflip` on.
