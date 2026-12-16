import { useEffect, useRef } from 'react';
import * as THREE from 'three';

export default function TalentGlobe({ className = '', onPulseRef }) {
  const mountRef = useRef(null);

  useEffect(() => {
    const mountEl = mountRef.current;
    if (!mountEl) return;

    // 1. Scene, Camera, Renderer
    const scene = new THREE.Scene();

    let width = mountEl.clientWidth || 500;
    let height = mountEl.clientHeight || 500;

    const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 1000);
    camera.position.z = 240;

    const renderer = new THREE.WebGLRenderer({
      alpha: true,
      antialias: true,
      powerPreference: 'high-performance'
    });
    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(0x000000, 0);
    mountEl.appendChild(renderer.domElement);

    // 2. Group for the entire globe assembly
    const globeGroup = new THREE.Group();
    scene.add(globeGroup);

    const GLOBE_RADIUS = 88;

    // 3. Atmosphere / Core Glow Mesh (Dark translucent inner sphere)
    const coreGeo = new THREE.SphereGeometry(GLOBE_RADIUS * 0.98, 48, 48);
    const coreMat = new THREE.MeshBasicMaterial({
      color: 0x0c1126,
      transparent: true,
      opacity: 0.85,
      wireframe: false
    });
    const coreMesh = new THREE.Mesh(coreGeo, coreMat);
    globeGroup.add(coreMesh);

    // 4. Latitude and Longitude Spherical Rings (Curved talent ecosystem lines)
    const ringsGroup = new THREE.Group();
    globeGroup.add(ringsGroup);

    // Latitudes
    for (let lat = -60; lat <= 60; lat += 20) {
      const phi = (90 - lat) * (Math.PI / 180);
      const r = GLOBE_RADIUS * Math.sin(phi);
      const y = GLOBE_RADIUS * Math.cos(phi);
      const latGeo = new THREE.BufferGeometry();
      const points = [];
      const segments = 64;
      for (let i = 0; i <= segments; i++) {
        const theta = (i / segments) * Math.PI * 2;
        points.push(new THREE.Vector3(r * Math.cos(theta), y, r * Math.sin(theta)));
      }
      latGeo.setFromPoints(points);
      const isEquator = lat === 0;
      const latMat = new THREE.LineBasicMaterial({
        color: isEquator ? 0x27e0c3 : 0x7065f5,
        transparent: true,
        opacity: isEquator ? 0.38 : 0.18,
        linewidth: 1
      });
      const line = new THREE.Line(latGeo, latMat);
      ringsGroup.add(line);
    }

    // Longitudes
    for (let lon = 0; lon < 180; lon += 30) {
      const lonGeo = new THREE.BufferGeometry();
      const points = [];
      const segments = 64;
      for (let i = 0; i <= segments; i++) {
        const phi = (i / segments) * Math.PI * 2;
        const x = GLOBE_RADIUS * Math.sin(phi) * Math.cos((lon * Math.PI) / 180);
        const y = GLOBE_RADIUS * Math.cos(phi);
        const z = GLOBE_RADIUS * Math.sin(phi) * Math.sin((lon * Math.PI) / 180);
        points.push(new THREE.Vector3(x, y, z));
      }
      lonGeo.setFromPoints(points);
      const lonMat = new THREE.LineBasicMaterial({
        color: lon % 60 === 0 ? 0x61ddf5 : 0x4f46e5,
        transparent: true,
        opacity: 0.16,
        linewidth: 1
      });
      const line = new THREE.Line(lonGeo, lonMat);
      ringsGroup.add(line);
    }

    // 5. Dense Talent Network Nodes (Global candidate & recruiter clusters)
    const nodeCount = 420;
    const nodePositions = [];
    const nodeColors = [];
    const baseNodes = [];

    const palette = [
      new THREE.Color(0x61ddf5), // Cyan
      new THREE.Color(0x7065f5), // Electric Indigo
      new THREE.Color(0x27e0c3), // Vibrant Teal
      new THREE.Color(0xa855f7), // Violet
      new THREE.Color(0xffffff)  // Crisp white active node
    ];

    // Distribute points on sphere using Fibonacci spiral
    const phiWeight = Math.PI * (3 - Math.sqrt(5)); // Golden ratio angle
    for (let i = 0; i < nodeCount; i++) {
      const y = 1 - (i / (nodeCount - 1)) * 2; // -1 to 1
      const radiusAtY = Math.sqrt(1 - y * y);
      const theta = phiWeight * i;

      const x = Math.cos(theta) * radiusAtY;
      const z = Math.sin(theta) * radiusAtY;

      // Slight variance in radius for organic 3D cloud depth
      const r = GLOBE_RADIUS * (0.99 + Math.random() * 0.04);
      const pos = new THREE.Vector3(x * r, y * r, z * r);
      baseNodes.push(pos.clone());

      nodePositions.push(pos.x, pos.y, pos.z);

      const c = palette[Math.floor(Math.random() * palette.length)];
      nodeColors.push(c.r, c.g, c.b);
    }

    const nodeGeo = new THREE.BufferGeometry();
    nodeGeo.setAttribute('position', new THREE.Float32BufferAttribute(nodePositions, 3));
    nodeGeo.setAttribute('color', new THREE.Float32BufferAttribute(nodeColors, 3));

    // Canvas texture for circular particle glow
    const pCanvas = document.createElement('canvas');
    pCanvas.width = 32;
    pCanvas.height = 32;
    const pCtx = pCanvas.getContext('2d');
    const gradient = pCtx.createRadialGradient(16, 16, 0, 16, 16, 16);
    gradient.addColorStop(0, 'rgba(255, 255, 255, 1)');
    gradient.addColorStop(0.3, 'rgba(97, 221, 245, 0.8)');
    gradient.addColorStop(0.7, 'rgba(112, 101, 245, 0.25)');
    gradient.addColorStop(1, 'rgba(0, 0, 0, 0)');
    pCtx.fillStyle = gradient;
    pCtx.fillRect(0, 0, 32, 32);

    const particleTexture = new THREE.CanvasTexture(pCanvas);

    const nodeMat = new THREE.PointsMaterial({
      size: 5.5,
      vertexColors: true,
      map: particleTexture,
      transparent: true,
      opacity: 0.92,
      blending: THREE.AdditiveBlending,
      depthWrite: false
    });

    const nodePoints = new THREE.Points(nodeGeo, nodeMat);
    globeGroup.add(nodePoints);

    // 6. Interconnected Synaptic Talent Lines (Connecting proximate talent hubs)
    const linePairs = [];
    const maxLineDist = 34;
    for (let i = 0; i < baseNodes.length; i++) {
      for (let j = i + 1; j < baseNodes.length; j++) {
        const d = baseNodes[i].distanceTo(baseNodes[j]);
        if (d < maxLineDist && Math.random() < 0.35) {
          linePairs.push(baseNodes[i], baseNodes[j]);
        }
      }
    }

    const synapticGeo = new THREE.BufferGeometry();
    synapticGeo.setFromPoints(linePairs);

    const synapticMat = new THREE.LineBasicMaterial({
      color: 0x61ddf5,
      transparent: true,
      opacity: 0.22,
      blending: THREE.AdditiveBlending
    });
    const synapticMesh = new THREE.LineSegments(synapticGeo, synapticMat);
    globeGroup.add(synapticMesh);

    // 7. Outer Atmospheric Aura Corona
    const auraGeo = new THREE.SphereGeometry(GLOBE_RADIUS * 1.15, 32, 32);
    const auraMat = new THREE.MeshBasicMaterial({
      color: 0x7065f5,
      transparent: true,
      opacity: 0.08,
      wireframe: true,
      blending: THREE.AdditiveBlending
    });
    const auraMesh = new THREE.Mesh(auraGeo, auraMat);
    globeGroup.add(auraMesh);

    // 8. Interactive Pulses / Waves on Click & Ping
    let pulseScale = 1.0;
    let pulseOpacity = 0.0;
    const pulseGeo = new THREE.RingGeometry(GLOBE_RADIUS * 0.95, GLOBE_RADIUS * 1.05, 48);
    const pulseMat = new THREE.MeshBasicMaterial({
      color: 0x27e0c3,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.0,
      blending: THREE.AdditiveBlending
    });
    const pulseMesh = new THREE.Mesh(pulseGeo, pulseMat);
    pulseMesh.rotation.x = Math.PI / 2;
    globeGroup.add(pulseMesh);

    // Tilt the globe naturally like earth (23.5 degrees)
    globeGroup.rotation.z = THREE.MathUtils.degToRad(18);

    // Mouse Interactivity
    let targetRotationX = 0;
    let targetRotationY = 0;
    let mouseInfluenceX = 0;
    let mouseInfluenceY = 0;

    const onMouseMove = (e) => {
      const rect = mountEl.getBoundingClientRect();
      const clientX = e.clientX - rect.left;
      const clientY = e.clientY - rect.top;

      // Normalized to -1 .. 1
      const nx = (clientX / rect.width) * 2 - 1;
      const ny = -(clientY / rect.height) * 2 + 1;

      mouseInfluenceY = nx * 0.35;
      mouseInfluenceX = -ny * 0.25;
    };

    const triggerPulse = () => {
      pulseScale = 1.0;
      pulseOpacity = 0.8;
    };

    if (onPulseRef) {
      onPulseRef.current = triggerPulse;
    }

    const onClick = () => {
      triggerPulse();
    };

    window.addEventListener('mousemove', onMouseMove);
    mountEl.addEventListener('click', onClick);

    // Window Resize
    const handleResize = () => {
      if (!mountEl) return;
      const nw = mountEl.clientWidth || 500;
      const nh = mountEl.clientHeight || 500;
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh);
    };

    const resizeObserver = new ResizeObserver(handleResize);
    resizeObserver.observe(mountEl);

    // Animation Loop
    const clock = new THREE.Clock();
    let animationId;

    const animate = () => {
      animationId = requestAnimationFrame(animate);

      const delta = clock.getDelta();
      const elapsed = clock.getElapsedTime();

      // Constant slow smooth rotation around Y axis
      globeGroup.rotation.y += delta * 0.18;

      // Smooth lerp to mouse tilt
      targetRotationY += (mouseInfluenceY - targetRotationY) * 0.05;
      targetRotationX += (mouseInfluenceX - targetRotationX) * 0.05;

      globeGroup.rotation.y += targetRotationY * 0.02;
      globeGroup.rotation.x = targetRotationX;

      // Atmospheric secondary oscillation
      auraMesh.rotation.y -= delta * 0.08;
      auraMesh.rotation.x = Math.sin(elapsed * 0.5) * 0.05;

      // Soft periodic pulsing of synaptic lines
      synapticMat.opacity = 0.16 + 0.12 * Math.sin(elapsed * 2.2);

      // Click pulse expansion
      if (pulseOpacity > 0.01) {
        pulseScale += delta * 1.8;
        pulseOpacity -= delta * 0.8;
        pulseMesh.scale.set(pulseScale, pulseScale, pulseScale);
        pulseMat.opacity = Math.max(0, pulseOpacity);
      }

      renderer.render(scene, camera);
    };

    animate();

    // Cleanup
    return () => {
      cancelAnimationFrame(animationId);
      window.removeEventListener('mousemove', onMouseMove);
      mountEl.removeEventListener('click', onClick);
      resizeObserver.disconnect();

      if (mountEl.contains(renderer.domElement)) {
        mountEl.removeChild(renderer.domElement);
      }

      coreGeo.dispose();
      coreMat.dispose();
      nodeGeo.dispose();
      nodeMat.dispose();
      synapticGeo.dispose();
      synapticMat.dispose();
      auraGeo.dispose();
      auraMat.dispose();
      pulseGeo.dispose();
      pulseMat.dispose();
      particleTexture.dispose();
      renderer.dispose();
    };
  }, []);

  return (
    <div
      ref={mountRef}
      className={`relative w-full h-full cursor-grab active:cursor-grabbing ${className}`}
    />
  );
}
