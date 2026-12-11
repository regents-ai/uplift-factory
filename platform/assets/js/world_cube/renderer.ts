/**
 * Draws the world cube with WebGPU through vgpu. Loaded only once the cube is
 * really going to be shown; the page owns the camera and hands a view over for
 * each frame, and this module only draws it.
 */
import {prepareShader} from "@vgpu/wgsl/prepare"
import {effect, frame, surface} from "vgpu"

import type {IslandRenderer} from "../canvas_island"
import {pageDevice} from "../value_cards/shared_device"
import {worldCubeWgsl} from "./shader"
import type {WorldCubeView} from "./view"

export type WorldCubeRenderer = IslandRenderer & {
  /** Width over height of the picture as last drawn. */
  aspect(): number
}

export async function createWorldCubeRenderer(
  canvas: HTMLCanvasElement,
  size: readonly [number, number],
  onDeviceLost: () => void,
  nextView: () => WorldCubeView,
): Promise<WorldCubeRenderer> {
  let disposed = false
  const onLost = () => {
    if (!disposed) onDeviceLost()
  }
  const shared = await pageDevice.join(onLost)
  const {gpu} = shared
  let stage: ReturnType<typeof surface> | undefined
  let cube: ReturnType<typeof effect> | undefined

  try {
    stage = surface(gpu, canvas, {autoResize: false, alphaMode: "opaque", label: "world-cube"})
    stage.resize([size[0], size[1]])
    cube = effect(gpu, prepareShader(worldCubeWgsl, "world_cube.wgsl"), {label: "world-cube.rooms"})
    await cube.compile(stage)
    const output = stage
    const pass = cube

    let view = nextView()

    return {
      resize(width, height) {
        output.resize([width, height])
      },
      // The cube never comes to rest: every frame is a new one.
      step() {
        view = nextView()
        return true
      },
      present() {
        pass.set({
          params: {
            resolution: output.size,
            look: view.look,
            time: view.time,
            distance: view.distance,
            rotation: view.rotation,
            lens: view.lens,
            face: view.face,
            hover: view.hover,
            glow: view.glow,
            shift: view.shift,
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
