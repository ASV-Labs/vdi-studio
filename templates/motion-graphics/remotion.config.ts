import {Config} from '@remotion/cli/config';

// Media lives in assets/ (v2's layout), so Remotion's staticFile() reads from there.
Config.setEntryPoint('src/index.ts');
Config.setPublicDir('assets');
Config.setVideoImageFormat('jpeg');
Config.setCodec('h264');
Config.setCrf(18);
Config.setPixelFormat('yuv420p');
Config.setAudioCodec('aac');
// Sandboxed agents that can't download Remotion's browser: point REMOTION_BROWSER at a Chrome headless shell.
if (process.env.REMOTION_BROWSER) Config.setBrowserExecutable(process.env.REMOTION_BROWSER);
