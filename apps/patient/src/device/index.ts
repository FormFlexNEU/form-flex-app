import { config } from "../config";
import type { DeviceLink } from "./types";
import { SimulatorLink, simulatorPersona, simulatorRecording } from "./simulator";

let link: DeviceLink | null = null;

/** Single shared link, chosen by EXPO_PUBLIC_DEVICE_MODE. */
export function getDeviceLink(): DeviceLink {
  if (!link) {
    if (config.deviceMode === "bridge") {
      const { BridgeLink } = require("./bridge") as typeof import("./bridge");
      link = new BridgeLink(config.bridgeUrl);
    } else if (config.deviceMode === "sensors") {
      const { SensorsLink } = require("./sensors") as typeof import("./sensors");
      link = new SensorsLink();
    } else if (config.deviceMode === "ble") {
      // Required lazily so the simulator build never loads the native BLE module.
      const { BleLink } = require("./ble") as typeof import("./ble");
      link = new BleLink();
    } else {
      link = new SimulatorLink(
        simulatorPersona(config.simulatorPersona),
        130,
        simulatorRecording(config.simulatorPersona),
        config.simulatorSpeed,
      );
    }
  }
  return link;
}

export * from "./types";
