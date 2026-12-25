// 3D mesh models from the data folders (glTF / OBJ), drawn with three.js in a MapLibre custom layer.
// three.js is loaded only when a map actually shows a model. Each model is rendered with its own projection matrix
// (computed in double precision) so large mercator coordinates do not jitter.
import maplibregl from 'maplibre-gl'

let libs = null
const loadLibs = () => (libs = libs || Promise.all([
  import('three'),
  import('three/examples/jsm/loaders/GLTFLoader.js'),
  import('three/examples/jsm/loaders/OBJLoader.js'),
  import('three/examples/jsm/loaders/MTLLoader.js'),
]).then(([THREE, g, o, m]) => ({ THREE, GLTFLoader: g.GLTFLoader, OBJLoader: o.OBJLoader, MTLLoader: m.MTLLoader })))

const withTok = (u, tok) => (tok ? u + (u.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(tok) : u)

async function loadOne(L, m, tok) {
  const { THREE, GLTFLoader, OBJLoader, MTLLoader } = L
  const mgr = new THREE.LoadingManager()
  mgr.setURLModifier((u) => withTok(u, tok))          // textures, .bin and .mtl come from the model's own folder
  if (m.format === 'obj') {
    const ol = new OBJLoader(mgr)
    if (m.mtl) {
      const mats = await new MTLLoader(mgr).setResourcePath(m.url.replace(/[^/]+$/, '')).loadAsync(m.mtl)
      mats.preload(); ol.setMaterials(mats)
    }
    const obj = await ol.loadAsync(m.url)
    if (!m.mtl) obj.traverse((c) => { if (c.isMesh) c.material = new THREE.MeshStandardMaterial({ color: 0xd9c9a3, roughness: 0.85, side: THREE.DoubleSide }) })
    return obj
  }
  const g = await new GLTFLoader(mgr).loadAsync(m.url)
  return g.scene
}

export function modelsLayer(models, opts) {
  // opts: () => ({ token, terrain, exaggeration })
  const st = { scenes: [], camera: null, renderer: null, map: null }
  return {
    id: 'models3d', type: 'custom', renderingMode: '3d',
    async onAdd(map, gl) {
      st.map = map
      const L = await loadLibs()
      const { THREE } = L
      st.THREE = THREE
      st.camera = new THREE.Camera()
      st.renderer = new THREE.WebGLRenderer({ canvas: map.getCanvas(), context: gl, antialias: true })
      st.renderer.autoClear = false
      for (const m of models) {
        try {
          const obj = await loadOne(L, m, opts().token)
          const scene = new THREE.Scene()
          scene.add(new THREE.AmbientLight(0xffffff, 1.4))
          const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(0.4, -0.6, 1); scene.add(sun)
          scene.add(obj)
          st.scenes.push({ m, scene })
          map.triggerRepaint()
        } catch (e) { console.warn('3D model', m.name, e) }
      }
    },
    render(gl, args) {
      const { THREE } = st
      if (!THREE || !st.renderer) return
      const matrix = args?.defaultProjectionData?.mainMatrix || args
      const o = opts()
      for (const { m, scene } of st.scenes) {
        const alt = o.terrain ? (m.height_m || 0) * (o.exaggeration || 1) : 0
        const mc = maplibregl.MercatorCoordinate.fromLngLat([m.lon, m.lat], alt)
        const s = mc.meterInMercatorCoordinateUnits() * (m.scale || 1)
        const up = m.up === 'y' ? new THREE.Matrix4().makeRotationX(Math.PI / 2) : new THREE.Matrix4()
        const rot = new THREE.Matrix4().makeRotationZ((-(m.rotation_deg || 0) * Math.PI) / 180)
        const l = new THREE.Matrix4().makeTranslation(mc.x, mc.y, mc.z).scale(new THREE.Vector3(s, -s, s)).multiply(rot).multiply(up)
        st.camera.projectionMatrix = new THREE.Matrix4().fromArray(matrix).multiply(l)
        st.renderer.resetState()
        st.renderer.render(scene, st.camera)
      }
    },
  }
}
