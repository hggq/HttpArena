<?php

namespace HttpArena\router;


use const GET;
use const HEAD;
use const JSON_UNESCAPED_SLASHES;
use const JSON_UNESCAPED_UNICODE;
use const OPTIONS;
use const POST;
use function count;
use function file_get_contents;
use function implode;
use function is_array;
use function is_numeric;
use function json_decode;
use function json_encode;
use function max;
use function min;
use function strcmp;
use function usort;
use Generator;
use Throwable;

use Bootgly\WPI\Nodes\HTTP_Server_CLI\Request;
use Bootgly\WPI\Nodes\HTTP_Server_CLI\Response;
use Bootgly\WPI\Nodes\HTTP_Server_CLI\Router;
use Bootgly\WPI\Nodes\HTTP_Server_CLI\Router\Middlewares\Compression;
use Bootgly\WPI\Nodes\WS_Server_CLI\Events;
use Bootgly\WPI\Nodes\WS_Server_CLI\Message;
use Bootgly\WPI\Nodes\WS_Server_CLI\Session;
use Bootgly\WPI\Nodes\WS_Server_CLI\Upgrade;
use Web\App\Statics;


// ! The 50-item dataset HttpArena mounts, read once per worker
$Dataset = json_decode((string) @file_get_contents('/data/dataset.json'), true);
$Dataset = is_array($Dataset) ? $Dataset : [];

// # Integer query parameter, with a default
$Integer = static function (Request $Request, string $name, int $default): int {
   $value = $Request->queries[$name] ?? null;

   return is_numeric($value) ? (int) $value : $default;
};

$Compression = new Compression;

// ! The Web platform's static-file handler, jailed to `static/` (a link to the mounted /data/static)
$Statics = new Statics(path: 'static');

// ! The WebSocket endpoint `/ws` upgrades to, built before the workers fork: every message comes back
//   as it arrived (text or binary). `anonymous`: the benchmark clients carry no identity
$Echo = new Upgrade(anonymous: true);
// ! Return non-empty payloads so Packages::reading() gathers pipelined echoes into one write;
//   only empty messages go through send() (a returned '' sends nothing in WS Encoder_)
$Echo->on(Events::MessageReceived, static function (Session $Session, Message $Message): null|string {
   if ($Message->payload === '') {
      $Session->send('', $Message->binary);

      return null;
   }

   return $Message->payload;
});

return static function (Request $Request, Response $Response, Router $Router) use ($Dataset, $Integer, $Compression, $Statics, $Echo): Generator
{
   yield $Router->route('/pipeline', function (Request $Request, Response $Response) {
      return $Response->Plaintext->send('ok');
   }, GET);

   yield $Router->route('/baseline11', function (Request $Request, Response $Response) {
      $sum = 0;
      foreach ($Request->queries as $value) {
         $sum += (int) $value;
      }

      // ? POST adds the body (Content-Length or chunked)
      if ($Request->method === 'POST') {
         $sum += (int) $Request->input;
      }

      return $Response->Plaintext->send((string) $sum);
   }, [GET, POST]);

   // # baseline-h2 (:8443) and baseline-h2c (:8082)
   yield $Router->route('/baseline2', function (Request $Request, Response $Response) {
      $sum = 0;
      foreach ($Request->queries as $value) {
         $sum += (int) $value;
      }

      return $Response->Plaintext->send((string) $sum);
   }, GET);

   // # static-h2 (:8443) and static-tls (:8081): files read from disk per request
   yield $Router->route('/static/:file*', $Statics, [GET, HEAD]);

   // # 8gbit (:8081): the body comes back verbatim, Content-Length or chunked
   yield $Router->route('/echo', function (Request $Request, Response $Response) {
      return $Response(headers: ['Content-Type' => 'application/octet-stream'], body: $Request->input);
   }, POST);

   // # Compliance suites (h1 on :8080, h2 on :8443 and :8082): the same listeners, parser and router
   yield $Router->route('/', function (Request $Request, Response $Response) {
      return $Response->Plaintext->send('ok');
   }, [GET, HEAD]);

   yield $Router->route('/spec', function (Request $Request, Response $Response) {
      // ? POST: the body comes back verbatim, Content-Length or chunked
      if ($Request->method === 'POST') {
         return $Response(headers: ['Content-Type' => 'application/octet-stream'], body: $Request->input);
      }
      // ? OPTIONS: the methods the route accepts
      if ($Request->method === 'OPTIONS') {
         return $Response(headers: ['Allow' => 'GET, HEAD, POST, OPTIONS'], body: '');
      }

      // : GET and HEAD (the server drops the body of a HEAD response)
      return $Response->Plaintext->send('spec ok');
   }, [GET, HEAD, POST, OPTIONS]);

   // # Every request header as the server stored it, one `Name: Value` line per value
   yield $Router->route('/spec/headers', function (Request $Request, Response $Response) {
      $lines = [];
      foreach ($Request->headers as $name => $values) {
         foreach ((array) $values as $value) {
            $lines[] = "{$name}: {$value}";
         }
      }

      return $Response->Plaintext->send(implode("\n", $lines));
   }, [GET, POST]);

   yield $Router->route('/json/:count<int>', function (Request $Request, Response $Response) use ($Dataset, $Integer) {
      $count = max(0, min(50, (int) $this->Params->count));
      $multiplier = $Integer($Request, 'm', 1);

      $Items = [];
      for ($i = 0; $i < $count; $i++) {
         $Item = $Dataset[$i];
         $Item['total'] = $Item['price'] * $Item['quantity'] * $multiplier;
         $Items[] = $Item;
      }

      return $Response->JSON->send(
         json_encode(['items' => $Items, 'count' => $count], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)
      );
   }, GET, middlewares: [$Compression]);

   yield $Router->route('/async-db', function (Request $Request, Response $Response) use ($Integer) {
      $min = $Integer($Request, 'min', 10);
      $max = $Integer($Request, 'max', 50);
      $limit = max(1, min(50, $Integer($Request, 'limit', 50)));

      return $Response->defer(function (Response $Response) use ($min, $max, $limit): void {
         try {
            $Result = $Response->Database->fetch(
               'SELECT id, name, category, price, quantity, active, tags, rating_score, rating_count'
               . ' FROM items WHERE price BETWEEN $1 AND $2 LIMIT $3',
               [$min, $max, $limit]
            );

            $Items = [];
            foreach ($Result->rows as $row) {
               $Items[] = [
                  'id' => (int) $row['id'],
                  'name' => $row['name'],
                  'category' => $row['category'],
                  'price' => (int) $row['price'],
                  'quantity' => (int) $row['quantity'],
                  'active' => $row['active'] === true || $row['active'] === 't',
                  'tags' => is_array($row['tags']) ? $row['tags'] : json_decode((string) $row['tags'], true),
                  'rating' => ['score' => (int) $row['rating_score'], 'count' => (int) $row['rating_count']],
               ];
            }

            $Response->JSON->send(
               json_encode(['items' => $Items, 'count' => count($Items)], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)
            );
         }
         catch (Throwable $Throwable) {
            $Response(code: 500, body: $Throwable->getMessage());
         }
      });
   }, GET);

   yield $Router->route('/fortunes', function (Request $Request, Response $Response) {
      return $Response->defer(function (Response $Response): void {
         try {
            $Result = $Response->Database->fetch('SELECT id, message FROM fortune');

            $Fortunes = [];
            foreach ($Result->rows as $row) {
               $Fortunes[] = [
                  'id' => (int) $row['id'],
                  'message' => (string) $row['message'],
               ];
            }
            $Fortunes[] = [
               'id' => 0,
               'message' => 'Additional fortune added at request time.',
            ];

            usort($Fortunes, static fn (array $a, array $b): int => strcmp($a['message'], $b['message']));

            $Response->View->send('fortunes', ['fortunes' => $Fortunes]);
         }
         catch (Throwable $Throwable) {
            $Response(code: 500, body: $Throwable->getMessage());
         }
      });
   }, GET);

   // # echo-ws, echo-ws-pipeline and echo-ws-limited (:8080): the HTTP server's own port
   yield $Router->route('/ws', function (Request $Request, Response $Response) use ($Echo) {
      return $Response->upgrade($Echo);
   }, GET);

   yield $Router->route('/*', function (Request $Request, Response $Response) {
      return $Response(code: 404, body: 'Not Found');
   });
};
