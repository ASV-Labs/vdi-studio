import React from 'react';
import {Composition} from 'remotion';
import {Main} from './Main';
import tl from './timeline.json';

// One composition per format in edit-spec.json ("16x9", "9x16", "1x1", "4x5"), all from the same timeline.
// scripts/render.sh renders each one to out/final-<format>.mp4.
export const SIZES: Record<string, [number, number]> = {'16x9': [1920, 1080], '9x16': [1080, 1920], '1x1': [1080, 1080], '4x5': [1080, 1350]};

export const Root: React.FC = () => (
  <>
    {tl.formats.map((fmt: string) => (
      <Composition key={fmt} id={`Main-${fmt}`} component={Main} defaultProps={{format: fmt}}
        durationInFrames={Math.round(tl.duration * tl.fps)} fps={tl.fps} width={SIZES[fmt][0]} height={SIZES[fmt][1]} />
    ))}
  </>
);
