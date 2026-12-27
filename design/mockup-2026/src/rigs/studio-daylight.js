// studio-daylight.js — adapted from 3dviz-pro-max templates/rigs/lighting-studio.js
// (which encodes knowledge.lighting-mood-dark-studio-product verbatim).
// Departure from the record, made for a papercraft diorama and recorded here:
// the dark product studio becomes a warm daylight craft table — panels are wider
// and the key is warmed, environment intensity raised 0.15 -> 0.5 so paper layers
// separate softly (knowledge.style-papercraft: "soft light that reveals
// overlapping layers"), exposure via NeutralToneMapping instead of filmic.
import * as THREE from "three";
import { RectAreaLightUniformsLib } from "three/addons/lights/RectAreaLightUniformsLib.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

const DAYLIGHT_TABLE = {
  subject: [0, 0.5, 0],
  environmentIntensity: 0.45,
  distance: 4.2,
  key: { color: "#fff4e2", intensity: 9, width: 1.9, height: 2.5, elevationDeg: 42, azimuthDeg: 300 },
  fill: { color: "#e8f1f6", intensity: 3, width: 2.6, height: 1.8, elevationDeg: 16, azimuthDeg: 40 },
  rim: { color: "#ffffff", intensity: 5, width: 0.5, height: 2.0, elevationDeg: 26, azimuthDeg: 160 },
  contact: { color: "#ffffff", intensity: 0.85, mapSize: 1024, bias: -0.0002, normalBias: 0.03, extent: 7 },
};

export function createStudioRig(scene, renderer, options = {}) {
  RectAreaLightUniformsLib.init();
  const settings = { ...DAYLIGHT_TABLE, ...options };
  const subject = new THREE.Vector3(...settings.subject);
  const pmrem = new THREE.PMREMGenerator(renderer);
  const environment = pmrem.fromScene(new RoomEnvironment(), 0.04);
  scene.environment = environment.texture;
  scene.environmentIntensity = settings.environmentIntensity;

  const panels = {};
  for (const name of ["key", "fill", "rim"]) {
    const panel = settings[name];
    const light = new THREE.RectAreaLight(panel.color, panel.intensity, panel.width, panel.height);
    light.position
      .setFromSphericalCoords(
        settings.distance,
        THREE.MathUtils.degToRad(90 - panel.elevationDeg),
        THREE.MathUtils.degToRad(panel.azimuthDeg),
      )
      .add(subject);
    light.lookAt(subject);
    scene.add(light);
    panels[name] = light;
  }

  // RectAreaLights cast no shadow; this weak directional supplies the single contact shadow.
  const contact = new THREE.DirectionalLight(settings.contact.color, settings.contact.intensity);
  contact.position.set(subject.x, subject.y + 6.5, subject.z + 1.2);
  contact.target.position.copy(subject);
  contact.castShadow = true;
  contact.shadow.mapSize.set(settings.contact.mapSize, settings.contact.mapSize);
  contact.shadow.bias = settings.contact.bias;
  contact.shadow.normalBias = settings.contact.normalBias;
  const box = contact.shadow.camera;
  box.left = box.bottom = -settings.contact.extent;
  box.right = box.top = settings.contact.extent;
  box.updateProjectionMatrix();
  scene.add(contact, contact.target);

  return {
    ...panels,
    contact,
    environment,
    settings,
    dispose() {
      for (const light of [panels.key, panels.fill, panels.rim, contact]) {
        light.parent?.remove(light);
        light.shadow?.map?.dispose();
        light.dispose?.();
      }
      contact.target.parent?.remove(contact.target);
      scene.environment = null;
      environment.dispose();
      pmrem.dispose();
    },
  };
}
