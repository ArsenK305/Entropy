import onnxRuntimeWasmUrl from 'onnxruntime-web/ort-wasm-simd-threaded.asyncify.wasm?url'

interface OnnxRuntimeEnvironment {
  backends: {
    onnx: {
      wasm?: {
        proxy?: boolean
        wasmPaths?: unknown
      }
    }
  }
}

/** Keep ONNX Runtime's browser assets on the same origin as Angel Paint. */
export function configureLocalOnnxRuntime(env: OnnxRuntimeEnvironment): void {
  const wasm = env.backends.onnx.wasm
  if (!wasm) {
    throw new Error('ONNX Runtime WebAssembly backend is unavailable')
  }

  // The Vite URL import is content-hashed and points to the local build asset.
  // Supplying only the wasm file keeps the bundled factory module in use.
  wasm.proxy = false
  wasm.wasmPaths = { wasm: onnxRuntimeWasmUrl }
}
