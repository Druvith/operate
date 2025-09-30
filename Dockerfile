# Use Ubuntu 22.04 for a stable, full-featured base
FROM ubuntu:22.04

# Set frontend to noninteractive to avoid prompts during build
ENV DEBIAN_FRONTEND=noninteractive

# Install dependencies and Firefox-ESR from the PPA
RUN apt-get update && apt-get install -y --no-install-recommends \
    # Python and build tools
    python3.10 \
    python3-pip \
    python3-dev \
    build-essential \
    # GUI and window management
    xvfb \
    fluxbox \
    xterm \
    xauth \
    python3-tk \

    xterm \
    curl \
    wmctrl \
    && add-apt-repository -y ppa:mozillateam/ppa \
    && apt-get update \
    && apt-get install -y firefox-esr \
    && rm -rf /var/lib/apt/lists/*

# Set up a working directory
WORKDIR /app

# Copy requirements first for caching
COPY requirements.txt .

# Install Python dependencies
RUN pip3 install --no-cache-dir -r requirements.txt

# Copy the rest of the project
COPY . .

# Create distribution directory for Firefox policies
RUN mkdir -p /usr/lib/firefox-esr/distribution
COPY policies.json /usr/lib/firefox-esr/distribution/

# Expose the port
EXPOSE 8000

# Set the entrypoint
ENTRYPOINT ["./entrypoint.sh"]