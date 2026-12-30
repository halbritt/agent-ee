// The model is centered at the origin. Project its bounding box onto the
// viewing axis so a pan, an orbit or a zoom can never cut off a far corner.
export function depthRange(size, radius, eye, direction) {
  const { x, y, z } = direction;
  const center = -(eye.x * x + eye.y * y + eye.z * z);
  const extent = (size.x * Math.abs(x) + size.y * Math.abs(y) + size.z * Math.abs(z)) / 2;
  const margin = radius / 100;
  return {
    near: Math.max(radius / 1000, center - extent - margin),
    far: Math.max(radius, center + extent + margin),
  };
}
