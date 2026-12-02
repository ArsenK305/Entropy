import { describe, expect, it, vi } from 'vitest'

vi.mock('onnxruntime-web/ort-wasm-simd-threaded.asyncify.wasm?url', () => ({
  default: '/angel-paint/app/assets/ort-wasm-test.wasm'
}))

import { configureLocalOnnxRuntime } from './configureOnnxRuntime'

describe('configureLocalOnnxRuntime', () => {
  it('uses the local bundled WASM instead of the remote default', () => {
    const wasm = {
      proxy: true,
      wasmPaths: 'https://cdn.jsdelivr.net/npm/onnxruntime-web/'
    }
    const env = { backends: { onnx: { wasm } } }

    configureLocalOnnxRuntime(env)

    expect(wasm.proxy).toBe(false)
    expect(wasm.wasmPaths).toEqual({
      wasm: '/angel-paint/app/assets/ort-wasm-test.wasm'
    })
  })

  it('fails clearly if the browser runtime has no WASM backend', () => {
    expect(() =>
      configureLocalOnnxRuntime({ backends: { onnx: {} } })
    ).toThrow('ONNX Runtime WebAssembly backend is unavailable')
  })
})
