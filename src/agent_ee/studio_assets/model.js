// Load the existing local three.js modules only when the user opens a GLB.
import * as THREE from 'three';
import { GLTFLoader } from '/vendor/GLTFLoader.js';
import { OrbitControls } from '/vendor/OrbitControls.js';
import { depthRange } from './camera.js';

export async function display(container, url, signal, fail) {
  // KiCad exports a self-contained GLB. A model cannot redirect the browser to
  // arbitrary external textures or other files from the local workspace.
  const manager = new THREE.LoadingManager();
  manager.setURLModifier((source) => {
    if (/^blob:|^data:image\//.test(source)) return source;
    throw new Error('A self-contained KiCad model is required.');
  });
  const canvas = document.createElement('canvas');
  const context = canvas.getContext('webgl2', { antialias: true, alpha: true });
  if (!context) throw new Error('WebGL 2 is unavailable. Choose a still view or enable hardware acceleration.');
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error('Could not load the model (HTTP ' + response.status + ').');
  const gltf = await new GLTFLoader(manager).parseAsync(await response.arrayBuffer(), '');
  signal.throwIfAborted();
  const model = gltf.scene;
  // KiCad exports each silkscreen marking as a transparent primitive and
  // each mask as a sheet. A depth sort on their centers can draw the sheet
  // over the far half of the lettering. Draw these layers inside out, on
  // both faces. Preserve the exported materials and normal depth testing.
  model.traverse((node) => {
    if (!node.isMesh || !node.material?.transparent) return;
    const index = gltf.parser.associations.get(node)?.meshes;
    const name = gltf.parser.json.meshes[index]?.name || '';
    if (/_soldermask$/i.test(name)) node.renderOrder = -2;
    if (/_silkscreen$/i.test(name)) node.renderOrder = -1;
  });
  const box = new THREE.Box3().setFromObject(model);
  const size = box.getSize(new THREE.Vector3());
  const radius = size.length() / 2;
  if (!radius || !Number.isFinite(radius)) throw new Error('The exported model has no visible geometry.');
  model.position.sub(box.getCenter(new THREE.Vector3()));

  const renderer = new THREE.WebGLRenderer({ canvas, context, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = .95;
  const scene = new THREE.Scene();
  scene.add(model, new THREE.HemisphereLight(0xe0f5ff, 0xa2a8a8, 1.25));
  const key = new THREE.DirectionalLight(0xfff3df, 3.2);
  const fill = new THREE.DirectionalLight(0xc8e0ff, 1.45);
  key.position.set(2, 4, 3);
  fill.position.set(-3, -3, -2);
  scene.add(key, fill);
  const studio = new THREE.Scene();
  studio.background = new THREE.Color(0xa4a6a8);
  const generator = new THREE.PMREMGenerator(renderer);
  const reflection = generator.fromScene(studio);
  generator.dispose();
  scene.environment = reflection.texture;
  const camera = new THREE.PerspectiveCamera(34);
  const controls = new OrbitControls(camera, canvas);
  controls.minDistance = radius / 20;
  controls.maxDistance = radius * 20;
  const viewAxis = new THREE.Vector3();
  function draw() {
    // KiCad separates copper, mask and pads by microns. A fixed near plane
    // at inspection distance loses the depth needed to hide covered copper.
    const { near, far } = depthRange(size, radius, camera.position, camera.getWorldDirection(viewAxis));
    camera.near = near;
    camera.far = far;
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
  }
  let frame;
  function render() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(draw);
  }

  // Fit every corner of the saved model's bounding box in the perspective
  // frustum. KiCad GLB coordinates are Y up.
  function fit() {
    const direction = new THREE.Vector3(.78, 1.35, 1.45).normalize();
    controls.target.set(0, 0, 0);
    camera.position.copy(direction);
    camera.lookAt(controls.target);
    const inverse = camera.quaternion.clone().invert();
    const tangent = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    let distance = 0;
    for (const x of [-.5, .5]) for (const y of [-.5, .5]) for (const z of [-.5, .5]) {
      const point = new THREE.Vector3(x, y, z).multiply(size).applyQuaternion(inverse);
      distance = Math.max(distance, point.z + Math.max(Math.abs(point.x) / camera.aspect, Math.abs(point.y)) / tangent);
    }
    camera.position.copy(direction.multiplyScalar(distance * 1.07));
    controls.update();
    render();
  }
  function zoom(factor) {
    camera.position.sub(controls.target).multiplyScalar(1 / factor).add(controls.target);
    controls.update();
  }
  function resize() {
    const width = container.clientWidth, height = container.clientHeight;
    if (!width || !height) return;
    const previous = camera.aspect;
    camera.aspect = width / height;
    renderer.setSize(width, height, false);
    if (Math.abs(previous - camera.aspect) > .01) fit();
    else render();
  }
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', 'Interactive 3D model exported from KiCad');
  container.append(canvas);
  controls.addEventListener('change', render);
  const observer = new ResizeObserver(resize);
  observer.observe(container);
  resize();
  fit();
  canvas.addEventListener('webglcontextlost', () =>
    fail('The graphics context stopped. Select 3D again or open a still view.'), { signal });
  signal.addEventListener('abort', () => {
    observer.disconnect();
    controls.dispose();
    cancelAnimationFrame(frame);
    reflection.dispose();
    model.traverse((node) => {
      node.geometry?.dispose();
      if (!node.material) return;
      for (const material of [node.material].flat()) {
        for (const field of Object.values(material)) if (field?.isTexture) field.dispose();
        material.dispose();
      }
    });
    renderer.dispose();
    renderer.forceContextLoss();
  }, { once: true });
  function move(dx, dy) {
    if (dx) controls.rotateLeft(-dx * Math.PI / 12);
    if (dy) controls.rotateUp(-dy * Math.PI / 12);
    return true;
  }
  function snapshot() {
    draw();
    return new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
  }
  return { fit, zoom, move, snapshot };
}
