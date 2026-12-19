import subprocess

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def graphics_memory():
    try:
        found = subprocess.run(
            ['nvidia-smi', '--query-gpu=memory.total,memory.free', '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW,
        )
        rows = [[int(value) for value in line.split(',')] for line in found.stdout.splitlines() if line.strip()]
        return max(rows, key=lambda row: row[1], default=[0, 0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return [0, 0]
