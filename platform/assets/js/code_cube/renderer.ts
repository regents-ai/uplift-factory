/**
 * Draws the code cube with WebGPU through vgpu, on a clear canvas so the page
 * behind it shows round it. Loaded only once the cube is really going to be
 * shown; the page owns the camera and hands a view over for each frame.
 */
import {prepareShader} from "@vgpu/wgsl/prepare"
import {effect, frame, surface} from "vgpu"

import type {IslandRenderer} from "../canvas_island"
import {pageDevice} from "../value_cards/shared_device"
import type {WorldCubeView} from "../world_cube/view"
import {codeCubeWgsl} from "./shader"

/** Everything the shader needs to draw one frame: the world cube's camera, less its rooms. */
export type CodeCubeView = Pick<
  WorldCubeView,
  "rotation" | "distance" | "lens" | "shift" | "hover" | "glow" | "time"
>

export type CodeCubeRenderer = IslandRenderer & {
  /** Width over height of the picture as last drawn. */
  aspect(): number
}

export async function createCodeCubeRenderer(
  canvas: HTMLCanvasElement,
  size: readonly [number, number],
  onDeviceLost: () => void,
  nextView: () => CodeCubeView,
): Promise<CodeCubeRenderer> {
  let disposed = false
  const onLost = () => {
    if (!disposed) onDeviceLost()
  }
  const shared = await pageDevice.join(onLost)
  const {gpu} = shared
  let stage: ReturnType<typeof surface> | undefined
  let cube: ReturnType<typeof effect> | undefined

  try {
    stage = surface(gpu, canvas, {autoResize: false, alphaMode: "premultiplied", label: "code-cube"})
    stage.resize([size[0], size[1]])
    cube = effect(gpu, prepareShader(codeCubeWgsl, "code_cube.wgsl"), {label: "code-cube.rain"})
    await cube.compile(stage)
    const output = stage
    const pass = cube

    let view = nextView()

    return {
      resize(width, height) {
        output.resize([width, height])
      },
      // The code never stops falling: every frame is a new one.
      step() {
        view = nextView()
        return true
      },
      present() {
        pass.set({
          params: {
            resolution: output.size,
            time: view.time,
            distance: view.distance,
            rotation: view.rotation,
            lens: view.lens,
            hover: view.hover,
            glow: view.glow,
          },
        })
        frame(gpu, current => current.pass(output, pass))
      },
      settled() {
        return gpu.settled()
      },
      dispose() {
        if (disposed) return
        disposed = true
        pass.dispose()
        output.dispose()
        pageDevice.leave(shared, onLost)
      },
      aspect() {
        const [width, height] = output.size
        return width / height
      },
    }
  } catch (error) {
    disposed = true
    cube?.dispose()
    stage?.dispose()
    pageDevice.leave(shared, onLost)
    throw error
  }
}
