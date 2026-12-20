// Compiles contracts/*.sol with solc-js 0.8.28 (optimizer 200 runs, cancun),
// the same settings as the files in contracts/build/, and writes one JSON per
// contract there.
//   npm install --prefix <dir> solc@0.8.28
//   node contracts/compile.js <dir>/node_modules/solc QedemTokenFactory.sol [more.sol]
const fs = require("fs");
const path = require("path");

const [solcPath, ...files] = process.argv.slice(2);
if (!solcPath || !files.length) {
  console.error("usage: node contracts/compile.js <path to solc package> <File.sol>...");
  process.exit(2);
}
const solc = require(path.resolve(solcPath));
const dir = __dirname;
const OUT = process.env.OUT_DIR ? path.resolve(process.env.OUT_DIR) : path.join(dir, "build"); // test contracts: OUT_DIR=contracts/build/test
const settings = { optimizer: { enabled: true, runs: 200 }, evmVersion: "cancun" };
const input = {
  language: "Solidity",
  sources: Object.fromEntries(files.map(f => [f, { content: fs.readFileSync(path.join(dir, f), "utf8") }])),
  settings: { ...settings, outputSelection: { "*": { "*": ["abi", "evm.bytecode.object", "evm.deployedBytecode.object"] } } },
};
const findImports = p => {
  const f = path.join(dir, p);
  return fs.existsSync(f) ? { contents: fs.readFileSync(f, "utf8") } : { error: "not found: " + p };
};
const out = JSON.parse(solc.compile(JSON.stringify(input), { import: findImports }));
const errors = (out.errors || []).filter(e => e.severity === "error");
(out.errors || []).forEach(e => console.error(e.formattedMessage));
if (errors.length) process.exit(1);
for (const f of files) {
  const name = path.basename(f, ".sol");
  const c = out.contracts[f][name];
  const json = {
    contractName: name,
    compiler: "solc " + solc.version(),
    settings,
    abi: c.abi,
    bytecode: "0x" + c.evm.bytecode.object,
    deployedBytecode: "0x" + c.evm.deployedBytecode.object,
  };
  fs.writeFileSync(path.join(OUT, name + ".json"), JSON.stringify(json, null, 2) + "\n");
  console.log("wrote " + path.relative(dir, path.join(OUT, name + ".json")), (c.evm.deployedBytecode.object.length / 2) + " bytes");
}
