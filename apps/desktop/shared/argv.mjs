// Reference implementation of the commands.json argv builder (used by the dev bridge and tests).
// The Rust backend (src-tauri/src/commands.rs) implements the same rules; keep them in sync.

export class CommandError extends Error {}

function checkString(name, spec, value) {
  if (typeof value !== "string") throw new CommandError(`${name} must be a string`);
  if (value === "" && !spec.allow_empty) throw new CommandError(`${name} must not be empty`);
  if (value.startsWith("-")) throw new CommandError(`${name} must not start with '-'`);
  if (/[\u0000-\u001f]/.test(value)) throw new CommandError(`${name} must not contain control characters`);
  if (spec.max !== undefined && value.length > spec.max) throw new CommandError(`${name} exceeds ${spec.max} characters`);
  if (spec.pattern && !new RegExp(spec.pattern).test(value)) throw new CommandError(`${name} has an invalid format`);
  return value;
}

/** Validate params against the command spec. Returns normalized values. */
export function validate(command, params = {}) {
  const specs = command.params ?? {};
  for (const key of Object.keys(params)) {
    if (!(key in specs)) throw new CommandError(`unknown parameter ${key}`);
  }
  const out = {};
  for (const [name, spec] of Object.entries(specs)) {
    const value = params[name];
    if (value === undefined || value === null) {
      if (spec.required) throw new CommandError(`${name} is required`);
      continue;
    }
    switch (spec.type) {
      case "string":
        out[name] = checkString(name, spec, value);
        break;
      case "secret":
        if (typeof value !== "string" || !value || /[\r\n\u0000]/.test(value)) throw new CommandError(`${name} is invalid`);
        out[name] = value;
        break;
      case "text":
        if (typeof value !== "string" || !value || value.includes("\u0000") || (spec.max !== undefined && value.length > spec.max)) {
          throw new CommandError(`${name} is invalid`);
        }
        out[name] = value;
        break;
      case "path":
        if (typeof value !== "string" || !value || value.startsWith("-") || /[\u0000-\u001f]/.test(value)) {
          throw new CommandError(`${name} must be a file path`);
        }
        out[name] = value;
        break;
      case "string[]":
        if (!Array.isArray(value) || value.length > 64) throw new CommandError(`${name} must be a list`);
        out[name] = value.map((v, i) => checkString(`${name}[${i}]`, spec, v));
        break;
      case "int":
        if (!Number.isInteger(value) || (spec.min !== undefined && value < spec.min) || (spec.max !== undefined && value > spec.max)) {
          throw new CommandError(`${name} must be an integer in range`);
        }
        out[name] = value;
        break;
      case "bool":
        if (typeof value !== "boolean") throw new CommandError(`${name} must be a boolean`);
        out[name] = value;
        break;
      case "enum":
        if (!spec.values.includes(value)) throw new CommandError(`${name} must be one of ${spec.values.join(", ")}`);
        out[name] = value;
        break;
      default:
        throw new CommandError(`unsupported parameter type ${spec.type}`);
    }
  }
  return out;
}

/** Build the CLI argv and stdin for a command. */
export function buildArgv(command, params = {}) {
  const values = validate(command, params);
  const argv = [];
  for (const part of command.argv) {
    if (typeof part === "string") {
      argv.push(part);
    } else if ("flag" in part) {
      const v = values[part.param];
      if (v !== undefined) argv.push(part.flag, String(v));
    } else if ("repeat" in part) {
      for (const v of values[part.param] ?? []) argv.push(part.repeat, String(v));
    } else if ("bool" in part) {
      if (values[part.param] === true) argv.push(part.bool);
    } else if ("switch" in part) {
      const v = values[part.param];
      if (v !== undefined) argv.push(part.switch[String(v)]);
    } else if ("param" in part) {
      const v = values[part.param];
      if (v === undefined) throw new CommandError(`${part.param} is required`);
      argv.push(String(v));
    } else {
      throw new CommandError("invalid argv template");
    }
  }
  const stdin = command.stdin ? `${values[command.stdin] ?? ""}\n` : undefined;
  return { argv, stdin };
}
