# Live view integration requirement

Live streaming is a requested next capability, **not implemented or connected in this build**. The current backend reads completed uploaded recordings. FTP uploads do not constitute a live transport.

Reolink's [E1 Pro/E330 FAQ](https://support.reolink.com/articles/11569500995865-FAQs-Reolink-E1-Pro-E-Series-E330/) documents RTSP support for its listed hardware variants. The [RTSP guide](https://support.reolink.com/articles/900000630706-Introduction-to-RTSP/) describes main and sub streams and notes that browsers cannot consume RTSP directly. Exact hardware/firmware and enabled ports still require verification.

The proposed path is camera RTSP → verified private network/relay → authenticated server gateway → browser-supported live stream. A working Reolink-app UID connection is not proof that the server has this route. No home network route has been configured as part of this repository.

## Acceptance criteria

- A clear Live / Recordings switch, preserving the last archive time when returning.
- Live unavailable until a real source and authenticated browser playback have been verified. “Latest recording” is a separate, explicitly delayed archive view.
- Source addresses and credentials come from private server configuration, never public source, client JavaScript, API responses or logs.
- Prefer an existing camera substream for bandwidth savings; measure quality and browser compatibility. Avoid automatic expensive re-encoding where repackaging suffices.
- Start on demand, stop when unwatched, bounded buffers/processes, explicit disconnected/reconnecting states and resource headroom for independent FTPS ingestion.
- Use the same layout/audio interaction model, but do not claim frame synchronization between independent live feeds without validated capture timing.
- Test authenticated access, revocation, latency, slow networks, reconnection, desktop/iPhone compatibility and actual camera availability before claiming Live works.

The UI design task does not authorize camera/router port changes, exposing RTSP to the Internet, provisioning a VPN/relay, or altering the existing FTP/certificate stack. Those need a separate integration review with the owner.
