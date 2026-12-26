// OGC / Cesium 3D Tiles (tileset.json: b3dm, i3dm, pnts, glTF tiles) drawn in a MapLibre custom layer with three.js and
// 3d-tiles-renderer. Every file comes through the portal (/api/tiles3d/<id>/…, signed in with the session token).
//
// Each tileset is moved from earth-centred coordinates (ECEF) to a local east-north-up frame at its centre, then placed
// on the map like a mesh model. The three.js camera is rebuilt from MapLibre's own matrix every frame: projection from
// MapLibre's field of view and near/far planes, view = P⁻¹·M, so the tiles renderer picks the right level of detail
// (screen-space error) and culls tiles outside the view.
import maplibregl from 'maplibre-gl'

let libs = null
const loadLibs = () => (libs = libs || Promise.all([import('three'), import('3d-tiles-renderer'), import('3d-tiles-renderer/plugins'),
  import('three/examples/jsm/loaders/DRACOLoader.js'), import('three/examples/jsm/loaders/KTX2Loader.js')])
  .then(([THREE, T, P, D, K]) => ({ THREE, TilesRenderer: T.TilesRenderer, WGS84: T.WGS84_ELLIPSOID, GLTFExtensionsPlugin: P.GLTFExtensionsPlugin,
    DRACOLoader: D.DRACOLoader, KTX2Loader: K.KTX2Loader })))

export function tilesLayer(list, opts) {
  // opts: () => ({ token, terrain })
  const st = { items: [], map: null }
  if (import.meta.env?.DEV || window.__pdtDebug) window.__t3d = st
  return {
    id: 'tiles3d', type: 'custom', renderingMode: '3d',
    async onAdd(map, gl) {
      st.map = map
      const L = await loadLibs()
      const { THREE, TilesRenderer, WGS84, GLTFExtensionsPlugin, DRACOLoader, KTX2Loader } = L
      st.L = L
      st.renderer = new THREE.WebGLRenderer({ canvas: map.getCanvas(), context: gl, antialias: true })
      st.renderer.autoClear = false
      const draco = new DRACOLoader().setDecoderPath('/decoders/draco/')
      const ktx2 = new KTX2Loader().setTranscoderPath('/decoders/basis/').detectSupport(st.renderer)
      st.camera = new THREE.PerspectiveCamera()
      st.camera.matrixAutoUpdate = false
      st.camera.matrixWorldAutoUpdate = false
      const token = opts().token
      for (const s of list) {
        const tiles = new TilesRenderer(location.origin + s.root)
        tiles.fetchOptions = { headers: token ? { Authorization: 'Bearer ' + token } : {} }
        tiles.errorTarget = 8
        tiles.registerPlugin(new GLTFExtensionsPlugin({ dracoLoader: draco, ktxLoader: ktx2 }))
        tiles.group.matrixAutoUpdate = false
        const scene = new THREE.Scene()
        scene.add(new THREE.AmbientLight(0xffffff, 1.6))
        const sun = new THREE.DirectionalLight(0xffffff, 1.4); sun.position.set(0.4, -0.6, 1); scene.add(sun)
        scene.add(tiles.group)
        tiles.setCamera(st.camera)
        const it = { s, tiles, scene, frame: null, ground: null }
        tiles.addEventListener('load-root-tileset', () => {
          if (it.frame) return
          const sph = new THREE.Sphere()
          if (!tiles.getBoundingSphere(sph)) return
          const c = WGS84.getPositionToCartographic(sph.center, {})
          if (sph.center.length() < 6e6 || !isFinite(c.lat)) {      // not georeferenced: put it at its stated place or skip
            if (s.lon == null) { console.warn('3D Tiles', s.name, 'is not georeferenced'); return }
            it.frame = { lon: s.lon, lat: s.lat }
            tiles.group.matrix.identity()
          } else {
            const enu = WGS84.getEastNorthUpFrame(c.lat, c.lon, 0, new THREE.Matrix4())
            tiles.group.matrix.copy(enu).invert()           // ECEF → local metres: x east, y north, z up (ellipsoid height)
            it.frame = { lon: (c.lon * 180) / Math.PI, lat: (c.lat * 180) / Math.PI }
          }
          tiles.group.updateMatrixWorld(true)
          // ground = lowest corner of the root bounding box in the local frame (the model then stands on the map)
          const box = new THREE.Box3(), bm = new THREE.Matrix4()
          if (tiles.getOrientedBoundingBox(box, bm)) {
            let lo = Infinity
            for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
              const v = new THREE.Vector3(x, y, z).applyMatrix4(bm).applyMatrix4(tiles.group.matrix)
              lo = Math.min(lo, v.z)
            }
            if (isFinite(lo)) it.ground = lo
          }
          map.triggerRepaint()
        })
        tiles.addEventListener('load-model', () => map.triggerRepaint())
        tiles.addEventListener('load-error', (e) => console.warn('3D Tiles', s.name, e?.error || e))
        st.items.push(it)
      }
      map.triggerRepaint()
    },
    onRemove() {
      for (const it of st.items) it.tiles.dispose()
      st.items = []
    },
    render(gl, args) {
      const { L, map } = st
      if (!L || !st.renderer) return
      const { THREE } = L
      const matrix = args?.defaultProjectionData?.mainMatrix || args
      const tr = map.transform
      const cv = map.getCanvas()
      const w = cv.clientWidth || cv.width, h = cv.clientHeight || cv.height
      const fov = tr.fovInRadians != null ? tr.fovInRadians : ((tr.fov || 36.87) * Math.PI) / 180
      const P = new THREE.Matrix4().makePerspective(0, 0, 0, 0, 1, 2)
      {                                                    // same perspective MapLibre uses
        const near = tr.nearZ || 1, far = tr.farZ || 1e6, top = near * Math.tan(fov / 2), right = top * (w / h)
        P.makePerspective(-right, right, top, -top, near, far)
      }
      const o = opts()
      let loading = false
      for (const it of st.items) {
        if (!it.frame) { it.tiles.setResolution(st.camera, w, h); it.tiles.update(); loading = true; continue }
        const ground = o.terrain ? (map.queryTerrainElevation?.([it.frame.lon, it.frame.lat]) || 0) : 0
        const alt = ground - (it.ground || 0) + (it.s.height_offset_m || 0)
        const mc = maplibregl.MercatorCoordinate.fromLngLat([it.frame.lon, it.frame.lat], alt)
        const s = mc.meterInMercatorCoordinateUnits()
        const l = new THREE.Matrix4().makeTranslation(mc.x, mc.y, mc.z).scale(new THREE.Vector3(s, -s, s))
        const M = new THREE.Matrix4().fromArray(matrix).multiply(l)
        const cam = st.camera
        cam.projectionMatrix.copy(P)
        cam.projectionMatrixInverse.copy(P).invert()
        cam.matrixWorldInverse.copy(cam.projectionMatrixInverse).multiply(M)     // view = P⁻¹ · M (local metres → eye)
        cam.matrixWorld.copy(cam.matrixWorldInverse).invert()
        it.tiles.setResolution(cam, w, h)
        it.tiles.update()
        st.renderer.resetState()
        st.renderer.render(it.scene, cam)
        if (it.tiles.loadProgress < 1) loading = true
      }
      if (loading) map.triggerRepaint()
    },
  }
}
