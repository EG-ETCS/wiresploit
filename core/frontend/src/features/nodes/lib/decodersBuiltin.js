/**
 * Module: decodersBuiltin
 * Purpose: The UART, SPI and I2C decoder descriptions sigrok-cli 0.7.2 gives,
 *          used while a Node has not reported its own decoders (D-40).
 * Owner: Full Stack team
 *
 * A copy of node/agent/decoders_builtin.json (and Core's
 * app/models/decoders_builtin.json); captureConfig.test.js checks they agree.
 */

export const BUILTIN_DECODERS = [
  {
    "channels": [
      {
        "desc": "Serial clock line",
        "id": "scl",
        "name": "SCL",
        "required": true
      },
      {
        "desc": "Serial data line",
        "id": "sda",
        "name": "SDA",
        "required": true
      }
    ],
    "id": "i2c",
    "long_name": "Inter-Integrated Circuit",
    "name": "I\u00b2C",
    "options": [
      {
        "default": "shifted",
        "desc": "Displayed slave address format",
        "id": "address_format",
        "values": [
          "shifted",
          "unshifted"
        ]
      }
    ]
  },
  {
    "channels": [
      {
        "desc": "Clock",
        "id": "clk",
        "name": "CLK",
        "required": true
      },
      {
        "desc": "Master in, slave out",
        "id": "miso",
        "name": "MISO",
        "required": false
      },
      {
        "desc": "Master out, slave in",
        "id": "mosi",
        "name": "MOSI",
        "required": false
      },
      {
        "desc": "Chip-select",
        "id": "cs",
        "name": "CS#",
        "required": false
      }
    ],
    "id": "spi",
    "long_name": "Serial Peripheral Interface",
    "name": "SPI",
    "options": [
      {
        "default": "active-low",
        "desc": "CS# polarity",
        "id": "cs_polarity",
        "values": [
          "active-low",
          "active-high"
        ]
      },
      {
        "default": 0,
        "desc": "Clock polarity",
        "id": "cpol",
        "values": [
          0,
          1
        ]
      },
      {
        "default": 0,
        "desc": "Clock phase",
        "id": "cpha",
        "values": [
          0,
          1
        ]
      },
      {
        "default": "msb-first",
        "desc": "Bit order",
        "id": "bitorder",
        "values": [
          "msb-first",
          "lsb-first"
        ]
      },
      {
        "default": 8,
        "desc": "Word size",
        "id": "wordsize",
        "values": null
      }
    ]
  },
  {
    "channels": [
      {
        "desc": "UART receive line",
        "id": "rx",
        "name": "RX",
        "required": false
      },
      {
        "desc": "UART transmit line",
        "id": "tx",
        "name": "TX",
        "required": false
      }
    ],
    "id": "uart",
    "long_name": "Universal Asynchronous Receiver/Transmitter",
    "name": "UART",
    "options": [
      {
        "default": 115200,
        "desc": "Baud rate",
        "id": "baudrate",
        "values": null
      },
      {
        "default": 8,
        "desc": "Data bits",
        "id": "data_bits",
        "values": [
          5,
          6,
          7,
          8,
          9
        ]
      },
      {
        "default": "none",
        "desc": "Parity",
        "id": "parity",
        "values": [
          "none",
          "odd",
          "even",
          "zero",
          "one",
          "ignore"
        ]
      },
      {
        "default": 1.0,
        "desc": "Stop bits",
        "id": "stop_bits",
        "values": [
          0.0,
          0.5,
          1.0,
          1.5
        ]
      },
      {
        "default": "lsb-first",
        "desc": "Bit order",
        "id": "bit_order",
        "values": [
          "lsb-first",
          "msb-first"
        ]
      },
      {
        "default": "hex",
        "desc": "Data format",
        "id": "format",
        "values": [
          "ascii",
          "dec",
          "hex",
          "oct",
          "bin"
        ]
      },
      {
        "default": "no",
        "desc": "Invert RX",
        "id": "invert_rx",
        "values": [
          "yes",
          "no"
        ]
      },
      {
        "default": "no",
        "desc": "Invert TX",
        "id": "invert_tx",
        "values": [
          "yes",
          "no"
        ]
      },
      {
        "default": -1,
        "desc": "RX packet delimiter (decimal)",
        "id": "rx_packet_delim",
        "values": null
      },
      {
        "default": -1,
        "desc": "TX packet delimiter (decimal)",
        "id": "tx_packet_delim",
        "values": null
      },
      {
        "default": -1,
        "desc": "RX packet length",
        "id": "rx_packet_len",
        "values": null
      },
      {
        "default": -1,
        "desc": "TX packet length",
        "id": "tx_packet_len",
        "values": null
      }
    ]
  }
]
