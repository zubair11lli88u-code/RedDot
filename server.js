// Simplest tmux-like web terminal.
// WARNING: This server runs arbitrary shell commands sent from the browser.
// Run it ONLY locally, on a trusted machine, on a trusted network.

const express = require('express');
const path = require('path');
const { exec } = require('child_process');

const app = express();
const PORT = process.env.PORT || 3000;

// Allow reasonably large request/response bodies for command output.
app.use(express.json({ limit: '1mb' }));
app.use(express.static(path.join(__dirname, 'public')));

app.post('/run', (req, res) => {
  const command = (req.body && req.body.command) || '';
  if (typeof command !== 'string' || command.trim() === '') {
    return res.status(400).json({
      stdout: '',
      stderr: 'No command provided.',
      code: 1,
    });
  }

  exec(
    command,
    {
      shell: '/bin/sh',
      timeout: 30_000,
      maxBuffer: 5 * 1024 * 1024, // 5 MB
      cwd: process.cwd(),
      env: process.env,
    },
    (err, stdout, stderr) => {
      // err.code is the process exit code when the command runs; otherwise the signal/string.
      let code = 0;
      if (err) {
        if (typeof err.code === 'number') {
          code = err.code;
        } else if (err.killed) {
          code = 124; // conventional timeout exit code
        } else {
          code = 1;
        }
      }
      res.json({
        stdout: stdout || '',
        stderr: stderr || '',
        code,
      });
    }
  );
});

app.listen(PORT, () => {
  console.log(`Web terminal listening on http://localhost:${PORT}`);
});
