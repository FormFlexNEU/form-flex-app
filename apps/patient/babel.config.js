module.exports = function (api) {
  api.cache(true);
  return {
    presets: ["babel-preset-expo"],
    // In this npm workspace expo-router is installed under apps/patient/node_modules while
    // babel-preset-expo is hoisted to the repo root, so the preset can't detect the router and
    // skips its plugin (symptom: "Invalid call ... process.env.EXPO_ROUTER_APP_ROOT").
    // Add the plugin explicitly. Remove this if expo-router ends up hoisted to the root.
    plugins: [require("babel-preset-expo/build/expo-router-plugin").expoRouterBabelPlugin],
  };
};
