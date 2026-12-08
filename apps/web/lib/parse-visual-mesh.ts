import { Mesh, type Material } from "three";
import { ColladaLoader } from "three/addons/loaders/ColladaLoader.js";
import { STLLoader } from "three/addons/loaders/STLLoader.js";

export function parseVisualMesh(url: string, bytes: ArrayBuffer, material: Material) {
  const extension = url.split(".").at(-1)?.toLowerCase();
  if (extension === "stl") return new Mesh(new STLLoader().parse(bytes), material);
  if (extension === "dae") {
    const xml = new TextDecoder().decode(bytes);
    const result = new ColladaLoader().parse(xml, url.slice(0, url.lastIndexOf("/") + 1));
    // The URDF loader clears the imported scene's orientation on attach. This preserves
    // the source Z-up mesh axes while keeping Collada's unit scale and internal transforms.
    if (!result?.scene.children.length) throw new Error("Empty Collada scene");
    return result.scene;
  }
  throw new Error(`Unsupported visual mesh format: ${url}`);
}
