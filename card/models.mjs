// Shrinks the models in models/ and puts them into the integration. Nodes, names and calibration stay.
// Run: npm run models
import fs from 'node:fs';
import { NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { dequantize, meshopt } from '@gltf-transform/functions';
import { MeshoptDecoder, MeshoptEncoder } from 'meshoptimizer';

await MeshoptDecoder.ready; await MeshoptEncoder.ready;
const io = new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({ 'meshopt.decoder': MeshoptDecoder, 'meshopt.encoder': MeshoptEncoder });
const target = new URL('../custom_components/prusa_connect/frontend/3d_models/', import.meta.url);
fs.mkdirSync(target, { recursive: true });
for (const name of fs.readdirSync(new URL('models/', import.meta.url)).filter(n => n.endsWith('.glb'))) {
  const source = new URL('models/' + name, import.meta.url), out = new URL(name, target);
  const doc = await io.read(source.pathname);
  if (doc.getRoot().listExtensionsUsed().some(e => e.extensionName === 'EXT_meshopt_compression')) fs.copyFileSync(source, out);   // small already
  else {
    // 16 bits per axis: finer than 0.02 mm for a printer one metre tall
    await doc.transform(dequantize(), meshopt({ encoder: MeshoptEncoder, level: 'medium', quantizePosition: 16, quantizeNormal: 10 }));
    await io.write(out.pathname, doc);
  }
  console.log(name, fs.statSync(source).size, '->', fs.statSync(out).size);
}
