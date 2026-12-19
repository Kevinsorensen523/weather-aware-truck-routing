import L from 'leaflet'
import { colors } from './planning.js'

// A fixed color per risk band keeps clusters of low-risk points green.
function stamp(color) {
  const tile = document.createElement('canvas')
  tile.width = tile.height = 96
  const ctx = tile.getContext('2d')
  const gradient = ctx.createRadialGradient(48, 48, 0, 48, 48, 48)
  gradient.addColorStop(0, color + 'be')
  gradient.addColorStop(0.46, color + '66')
  gradient.addColorStop(1, color + '00')
  ctx.fillStyle = gradient
  ctx.fillRect(0, 0, 96, 96)
  return tile
}

export class HeatmapLayer extends L.Layer {
  canvas = L.DomUtil.create('canvas', 'leaflet-zoom-hide forecast-canvas')
  stamps = colors.map(stamp)
  points = []

  onAdd(map) {
    map.getPane('overlayPane').prepend(this.canvas)
    this.resize()
  }

  onRemove() {
    cancelAnimationFrame(this.frame)
    this.canvas.remove()
  }

  getEvents() {
    return { moveend: this.resize, resize: this.resize }
  }

  resize() {
    const { x, y } = this._map.getSize()
    this.canvas.width = x
    this.canvas.height = y
    L.DomUtil.setPosition(this.canvas, this._map.containerPointToLayerPoint([0, 0]))
    this.draw()
  }

  setPoints(points) {
    this.points = points
    if (this.frame == null) {
      this.frame = requestAnimationFrame(() => {
        this.frame = null
        this.draw()
      })
    }
  }

  // Keep the forecast readable at both continental and street scales.
  radius() {
    return Math.round(Math.min(110, Math.max(15, 42 * 2 ** ((this._map.getZoom() - 6.5) / 2))))
  }

  draw() {
    const ctx = this.canvas.getContext('2d')
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height)
    const r = this.radius()
    for (const { lat, lon, level } of this.points) {
      const { x, y } = this._map.latLngToContainerPoint([lat, lon])
      ctx.drawImage(this.stamps[level], x - r, y - r, 2 * r, 2 * r)
    }
  }
}
