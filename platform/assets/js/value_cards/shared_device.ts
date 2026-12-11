/**
 * Re-exports the shared page-wide WebGPU device pool from `regent_ui` so every
 * island on the page (holographic cards, value cards, theme switch, heroes, charts)
 * draws on a single shared `GPUDevice`.
 */
export {
  pageDevice,
  shareDevice,
  type Shareable,
  type Shared,
  type SharedDevicePool,
} from "../../vendor/regent_ui/vgpu_device.mjs"

/**
 * Releases any mix of vgpu resources (`Surface`, `Effect`, `Draw`, `Compute`,
 * `Target`, `StorageBuffer`, `SharedUniforms`, `Geometry`, `Texture`, etc.)
 * created on the shared page device so VRAM is freed before the last island leaves.
 */
export function release(...resources: readonly unknown[]): void {
  for (const resource of resources) {
    if (!resource || typeof resource !== "object") continue
    if ("dispose" in resource && typeof resource.dispose === "function") {
      resource.dispose()
    } else if ("destroy" in resource && typeof resource.destroy === "function") {
      resource.destroy()
    }
  }
}
