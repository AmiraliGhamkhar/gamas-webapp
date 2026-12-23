// Microphone resampler (AudioWorklet). A real file, not a blob: URL, so the
// production Content-Security-Policy can keep script-src at 'self'.
class GamasResampler extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.buf = new Float32Array(0);
    this.pos = 0;
  }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel || !channel.length) return true;
    const merged = new Float32Array(this.buf.length + channel.length);
    merged.set(this.buf);
    merged.set(channel, this.buf.length);
    this.buf = merged;
    let out = [];
    while (this.pos + 1 < this.buf.length) {
      const i = Math.floor(this.pos);
      const f = this.pos - i;
      const a = this.buf[i];
      const b = this.buf[i + 1];
      out.push(a + (b - a) * f);
      this.pos += this.ratio;
      if (out.length >= 640) {
        const chunk = Float32Array.from(out);
        this.port.postMessage(chunk, [chunk.buffer]);
        out = [];
      }
    }
    if (this.pos > 4096) {
      const keep = Math.max(0, Math.floor(this.pos) - 4);
      this.buf = this.buf.subarray(keep);
      this.pos -= keep;
    }
    if (out.length) {
      const chunk = Float32Array.from(out);
      this.port.postMessage(chunk, [chunk.buffer]);
    }
    return true;
  }
}
registerProcessor("gamas-resampler", GamasResampler);
