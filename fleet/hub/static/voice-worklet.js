// AudioWorkletProcessor that forwards input channel 0 PCM frames to the main thread.
// Served from /static/voice-worklet.js so it complies with CSP script-src 'self'.
class FredRecProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.stopped = false;
    this.port.onmessage = (ev) => {
      if (ev.data === "stop") this.stopped = true;
    };
  }

  process(inputs) {
    if (this.stopped) return false;
    const input = inputs[0];
    if (input && input[0] && input[0].length > 0) {
      // Copy because the audio engine reuses the underlying buffer across process() calls.
      const frame = new Float32Array(input[0]);
      this.port.postMessage(frame, [frame.buffer]);
    }
    return true;
  }
}

registerProcessor("fred-rec", FredRecProcessor);
